"""Coletor privado de links de publicações com vídeo, via API oficial."""
import csv
import io
import logging
import os
import re
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo
import requests

LOG = logging.getLogger('curadoria')
TZ = ZoneInfo('America/Sao_Paulo')
ALL_HISTORY = 0  # Sem data inicial; usa MAX_HISTORY_PAGES no bot.
PERIODS = {'24': ('Últimas 24 horas', 24), '168': ('Últimos 7 dias', 168),
           '720': ('Últimos 30 dias', 720), '100': ('Últimos 100 posts', None),
           'all': ('Todas as publicações do perfil', ALL_HISTORY)}
RESERVED = {'home', 'explore', 'search', 'settings', 'messages', 'i', 'intent', 'compose', 'notifications', 'login', 'signup', 'share', 'jobs'}
HEADERS = ['Data', 'Autor da publicação', 'Legenda original', 'Link da publicação', 'ID da publicação', 'Tipo de evidência', 'Link da fonte (quando disponível)']

class ApiError(Exception):
    pass

def parse_profile(text):
    text = text.strip()
    if text.startswith('@'):
        name = text[1:]
    else:
        if not text.lower().startswith(('https://', 'http://')):
            text = 'https://' + text
        try:
            url = urlsplit(text)
            if url.netloc.lower() not in {'x.com','www.x.com','twitter.com','www.twitter.com','mobile.twitter.com'}:
                return None
            name = url.path.strip('/')
        except ValueError:
            return None
    if not re.fullmatch(r'[A-Za-z0-9_]{1,15}', name) or name.lower() in RESERVED:
        return None
    return name.lower()

def api_request(method, url, **kwargs):
    # No URL, token, or raw response is exposed in logs or chat.
    try:
        r = requests.request(method, url, **kwargs)
    except requests.RequestException:
        raise ApiError('Falha de conexão com o serviço. Tente novamente.') from None
    if r.status_code >= 400:
        messages = {401:'Credencial inválida ou expirada.', 402:'Créditos da API insuficientes.',
                    403:'Acesso não permitido pela API.', 404:'Perfil ou recurso não encontrado.',
                    429:'Limite de consultas atingido. Tente novamente mais tarde.'}
        raise ApiError(messages.get(r.status_code, f'Serviço retornou HTTP {r.status_code}.'))
    try:
        result = r.json()
    except ValueError:
        raise ApiError('Resposta inválida do serviço.') from None
    if not isinstance(result, dict):
        raise ApiError('Resposta inesperada do serviço.')
    return result

class XClient:
    def __init__(self, token):
        self.headers = {'Authorization': 'Bearer ' + token}
    def get(self, path, **params):
        r = api_request('GET', 'https://api.x.com/2/' + path, params=params, headers=self.headers, timeout=35)
        if r.get('errors') and not r.get('data') and 'meta' not in r:
            raise ApiError('O X não retornou os dados solicitados. Confira o perfil e o acesso da API.')
        return r
    def collect(self, username, hours, max_pages):
        user = self.get('users/by/username/' + username, **{'user.fields':'protected,username'}).get('data')
        if not user:
            raise ApiError('Perfil não localizado.')
        if user.get('protected'):
            raise ApiError('Esta versão consulta somente perfis públicos.')
        username = user.get('username', username)
        params = {'max_results':100, 'exclude':'retweets,replies',
                  'post.fields':'created_at,attachments,note_post,entities',
                  'expansions':'attachments.media_keys,attachments.media_source_tweet', 'media.fields':'type,media_key'}
        if hours is not None and hours != ALL_HISTORY:
            params['start_time'] = (datetime.now(timezone.utc)-timedelta(hours=hours)).strftime('%Y-%m-%dT%H:%M:%SZ')
        elif hours is None:
            max_pages = 1
        rows, seen, tokens = [], set(), set()
        scanned = 0
        partial = False
        for page_number in range(1, max_pages + 1):
            try:
                page = self.get('users/' + str(user['id']) + '/tweets', **params)
            except ApiError as exc:
                if page_number == 1:
                    raise
                LOG.warning('Coleta interrompida na página %s: %s', page_number, exc)
                partial = True
                break
            posts = page.get('data') or []
            scanned += len(posts)
            rows.extend(extract_rows(page, username, seen))
            partial |= bool(page.get('errors'))
            token = (page.get('meta') or {}).get('next_token')
            LOG.info('Página %s/%s: %s posts; acumulado %s; próxima página: %s', page_number, max_pages, len(posts), scanned, bool(token))
            if not token:
                break
            if token in tokens:
                partial = True
                break
            tokens.add(token)
            params['pagination_token'] = token
        else:
            if hours is not None and token:
                partial = True
        rows.sort(key=lambda row: row['created'], reverse=True)
        return rows, scanned, partial

def video_reference(post):
    note = post.get('note_post') or post.get('note_tweet') or {}
    urls = []
    for obj in (post, note):
        for ent in (obj.get('entities') or {}).get('urls', []):
            urls.extend(ent.get(k, '') for k in ('expanded_url','unwound_url','url'))
        urls.extend(re.findall(r'https?://[^\s<>]+', obj.get('text') or ''))
    for url in urls:
        if not isinstance(url, str):
            continue
        try:
            u = urlsplit(url)
        except ValueError:
            continue
        if u.scheme != 'https' or u.netloc.lower() not in {'x.com','www.x.com','twitter.com','www.twitter.com','mobile.twitter.com'}:
            continue
        m = re.fullmatch(r'/([A-Za-z0-9_]{1,15}|i/web)/status/([0-9]{1,19})/video/[0-9]+/?', u.path.rstrip('.,)'))
        if m:
            return f'https://x.com/{m[1]}/status/{m[2]}'
    return ''


def extract_rows(page, username, seen):
    includes = page.get('includes') or {}
    media = {m['media_key']:m.get('type') for m in includes.get('media', []) if 'media_key' in m}
    sources = {str(t['id']):t for t in (includes.get('posts') or includes.get('tweets') or []) if 'id' in t}
    rows = []
    for p in page.get('data') or []:
        pid = str(p.get('id',''))
        if not pid.isdigit() or pid in seen:
            continue
        seen.add(pid)
        att = p.get('attachments') or {}
        types = [media.get(k) for k in att.get('media_keys', [])]
        ids = att.get('media_source_tweet_id') or []
        if isinstance(ids, str):
            ids = [ids]
        ids = [str(v) for v in ids if re.fullmatch(r'[0-9]{1,19}',str(v)) and str(v)!=pid]
        ref = video_reference(p)
        source_video = next((sid for sid in ids if any(media.get(k)=='video' for k in (sources.get(sid,{}).get('attachments') or {}).get('media_keys',[]))),None)
        if 'video' in types or source_video:
            evidence = 'Vídeo confirmado pela API'
        elif ref:
            evidence = 'Referência /video/ — verificar'
        elif ids and (not types or any(t is None for t in types)):
            evidence = 'Mídia de outra publicação — verificar'
        else:
            continue
        source = ref or (f'https://x.com/i/web/status/{source_video or ids[0]}' if ids else '')
        note = p.get('note_post') or p.get('note_tweet') or {}
        caption = note.get('text') or p.get('text','')
        created = p.get('created_at','')
        try:
            dt = datetime.fromisoformat(created.replace('Z','+00:00'))
            local = dt.astimezone(TZ).strftime('%d/%m/%Y %H:%M')
            created = dt.astimezone(timezone.utc).isoformat()
        except (ValueError, AttributeError):
            local = created or 'Não informada'
        rows.append({'created':created,'date':local,'author':'@'+username,'caption':caption,
                     'url':f'https://x.com/{username}/status/{pid}', 'id':pid,'evidence':evidence,'source':source})
    return rows

def safe_cell(value):
    # Excel formula injection prevention; text may receive a leading apostrophe.
    s = str(value)
    if s.lstrip().startswith(('=', '+', '-', '@')) or s.startswith(('\t','\r','\n')):
        return "'" + s
    return s

def make_csv(rows):
    out = io.StringIO(newline='')
    w = csv.writer(out, delimiter=';', quoting=csv.QUOTE_ALL)
    w.writerow(HEADERS)
    for row in rows:
        w.writerow([safe_cell(row[k]) for k in ('date','author','caption','url','id','evidence','source')])
    return out.getvalue().encode('utf-8-sig')

class Bot:
    def __init__(self, token, owner, x, max_pages, max_history_pages=40):
        self.base = 'https://api.telegram.org/bot' + token + '/'
        self.owner, self.x, self.max_pages = owner, x, max_pages
        self.max_history_pages = max_history_pages
    def call(self, method, data=None, files=None, timeout=40):
        kwargs = {'timeout':timeout}
        if files:
            kwargs.update(data=data, files=files)
        else:
            kwargs['json'] = data or {}
        r = api_request('POST', self.base + method, **kwargs)
        if not r.get('ok'):
            raise ApiError('Telegram recusou a solicitação.')
        return r.get('result')
    def send(self, chat, text, **kwargs):
        return self.call('sendMessage', {'chat_id':chat, 'text':text, **kwargs})
    def authorized(self, msg, sender):
        return msg.get('chat',{}).get('type')=='private' and sender.get('id')==self.owner and msg.get('chat',{}).get('id')==self.owner
    def handle(self, update):
        if 'callback_query' in update:
            cb = update['callback_query']; msg = cb.get('message') or {}
            if not self.authorized(msg, cb.get('from') or {}):
                self.call('answerCallbackQuery', {'callback_query_id':cb['id'], 'text':'Acesso restrito.'})
                return
            self.call('answerCallbackQuery', {'callback_query_id':cb['id']})
            data = cb.get('data','').split(':')
            if len(data)!=3 or data[0]!='collect' or data[1] not in PERIODS or parse_profile('@'+data[2]) != data[2]:
                return
            period, username = data[1:]
            chat = self.owner
            try:
                self.call('editMessageReplyMarkup', {'chat_id':chat,'message_id':msg['message_id'], 'reply_markup':{'inline_keyboard':[]}})
            except ApiError:
                pass
            pages = self.max_history_pages if period == 'all' else self.max_pages
            limit = f'\nTeto de segurança: {pages} páginas; a coleta termina antes se não houver próxima página.' if period == 'all' else ''
            self.send(chat, f'🔎 Consultando @{username} — {PERIODS[period][0]}…{limit}')
            try:
                rows, scanned, partial = self.x.collect(username, PERIODS[period][1], pages)
                warning = '\n⚠️ Resultado parcial: teto de páginas, interrupção da API ou dados incompletos.' if partial else ''
                content = make_csv(rows)
                self.call('sendDocument', {'chat_id':chat, 'caption':f'✅ @{username}\nPublicações consultadas: {scanned}\nRegistros de vídeo ou mídia a verificar: {len(rows)}{warning}\nEnvie outro perfil para nova coleta.'},
                          files={'document':(f'curadoria_{username}_{datetime.now(TZ):%Y%m%d_%H%M%S}.csv',content,'text/csv')}, timeout=90)
            except ApiError as e:
                self.send(chat, f'⚠️ {e}\nEnvie o perfil novamente para tentar outra coleta.')
            return
        msg = update.get('message') or {}
        if not self.authorized(msg, msg.get('from') or {}):
            return
        text = msg.get('text','').strip()
        if text in {'/start','/help'}:
            self.send(self.owner,'👋 Envie um link de perfil do X ou @usuario. Vou listar publicações com vídeo identificável e entregar um CSV. Use perfis próprios ou autorizados. Não publico nem baixo vídeos.')
            return
        username = parse_profile(text)
        if not username:
            self.send(self.owner,'Envie um link de perfil, como https://x.com/exemplo, ou @exemplo. Não envie link de um post individual.')
            return
        buttons = [{'text':label,'callback_data':f'collect:{key}:{username}'} for key,(label,_) in PERIODS.items()]
        self.send(self.owner,f'👤 Perfil: @{username}\nEscolha o período. Consultas à API podem consumir créditos.\nHistórico disponível: até {self.max_history_pages} páginas, sem filtro de data.',reply_markup={'inline_keyboard':[buttons[:2],buttons[2:4],buttons[4:]]})
    def run(self):
        self.call('deleteWebhook', {'drop_pending_updates':False})
        offset = None
        while True:
            try:
                params = {'timeout':30,'allowed_updates':['message','callback_query']}
                if offset is not None:
                    params['offset'] = offset
                for update in self.call('getUpdates',params,timeout=45) or []:
                    try:
                        self.handle(update)
                    except Exception as e:
                        LOG.error('Falha ao tratar atualização (%s).', type(e).__name__)
                    offset = update['update_id']+1
            except ApiError as e:
                LOG.warning('Polling: %s',e)
                time.sleep(10)

def main():
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s')
    required = ['TELEGRAM_BOT_TOKEN','TELEGRAM_OWNER_ID','X_BEARER_TOKEN']
    missing = [k for k in required if not os.getenv(k)]
    if missing:
        raise SystemExit('Variáveis faltando: '+', '.join(missing))
    owner = int(os.environ['TELEGRAM_OWNER_ID'])
    max_pages = int(os.getenv('MAX_PAGES','3'))
    max_history_pages = int(os.getenv('MAX_HISTORY_PAGES','40'))
    if owner <= 0 or not 1<=max_pages<=10 or not 1<=max_history_pages<=100:
        raise SystemExit('OWNER_ID positivo; MAX_PAGES entre 1 e 10; MAX_HISTORY_PAGES entre 1 e 100.')
    Bot(os.environ['TELEGRAM_BOT_TOKEN'],owner,XClient(os.environ['X_BEARER_TOKEN']),max_pages,max_history_pages).run()

if __name__=='__main__':
    main()
