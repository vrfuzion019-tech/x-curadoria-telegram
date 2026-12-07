import unittest
from unittest.mock import Mock
import csv,io
from bot import parse_profile,extract_rows,make_csv,XClient,Bot,ALL_HISTORY,ApiError

PAGE={'data':[{'id':'123','created_at':'2026-12-06T15:00:00Z','text':'=1+1','attachments':{'media_keys':['v']}},{'id':'456','text':'foto','attachments':{'media_keys':['p']}}], 'includes':{'media':[{'media_key':'v','type':'video'},{'media_key':'p','type':'photo'}]}}
class TestBot(unittest.TestCase):
    def test_profile(self):
        self.assertEqual(parse_profile('https://x.com/Exemplo?s=20'),'exemplo')
        self.assertEqual(parse_profile('@Exemplo'),'exemplo')
        for s in ['https://x.com/u/status/123','https://bad.test/x.com','@home','https://x.com@evil.test/user']:
            self.assertIsNone(parse_profile(s))
    def test_rows_csv(self):
        seen=set(); rows=extract_rows(PAGE,'exemplo',seen)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['date'],'06/12/2026 12:00')
        self.assertEqual(extract_rows(PAGE,'exemplo',seen),[])
        data=list(csv.reader(io.StringIO(make_csv(rows).decode('utf-8-sig')),delimiter=';'))
        self.assertEqual(data[1][2],"'=1+1")
        self.assertEqual(data[1][3],'https://x.com/exemplo/status/123')
    def test_embedded(self):
        page={'data':[{'id':'10','text':'teste https://t.co/abc','entities':{'urls':[{'expanded_url':'https://x.com/exemplo/status/20/video/1'}]}},{'id':'11','attachments':{'media_source_tweet_id':['21']}},{'id':'12','attachments':{'media_keys':['v'],'media_source_tweet_id':['22']}},{'id':'13','text':'https://example.com/x.com/exemplo/status/20/video/1'}], 'includes':{'media':[{'media_key':'v','type':'video'}]}}
        rows=extract_rows(page,'teste',set())
        self.assertEqual(len(rows),3)
        self.assertEqual(rows[0]['source'],'https://x.com/exemplo/status/20')
        self.assertIn('verificar',rows[0]['evidence'])
        self.assertIn('verificar',rows[1]['evidence'])
        self.assertEqual(rows[2]['evidence'],'Vídeo confirmado pela API')
    def test_pagination(self):
        x=XClient('fake'); x.get=Mock(side_effect=[{'data':{'id':'7','username':'exemplo'}},{**PAGE,'meta':{'next_token':'a'}},PAGE])
        rows,n,partial=x.collect('exemplo',24,2)
        self.assertEqual((len(rows),n,partial),(1,4,False))
        self.assertEqual(x.get.call_args.kwargs['pagination_token'],'a')
    def test_limit(self):
        x=XClient('fake'); x.get=Mock(side_effect=[{'data':{'id':'7'}},{**PAGE,'meta':{'next_token':'a'}}])
        self.assertTrue(x.collect('exemplo',24,1)[2])
    def test_all_history(self):
        x=XClient('fake'); x.get=Mock(side_effect=[{'data':{'id':'7','username':'exemplo'}},{**PAGE,'meta':{'next_token':'a'}},PAGE])
        rows,n,partial=x.collect('exemplo',ALL_HISTORY,8)
        self.assertEqual((len(rows),n,partial),(1,4,False))
        self.assertEqual(x.get.call_count,3)
        for call in x.get.call_args_list[1:]:
            self.assertNotIn('start_time',call.kwargs)
        self.assertEqual(x.get.call_args.kwargs['pagination_token'],'a')
    def test_all_history_cap(self):
        x=XClient('fake'); x.get=Mock(side_effect=[{'data':{'id':'7'}},{**PAGE,'meta':{'next_token':'a'}}])
        self.assertTrue(x.collect('exemplo',ALL_HISTORY,1)[2])
    def test_recent_100_still_one_page(self):
        x=XClient('fake'); x.get=Mock(side_effect=[{'data':{'id':'7'}},{**PAGE,'meta':{'next_token':'a'}}])
        self.assertFalse(x.collect('exemplo',None,8)[2])
        self.assertEqual(x.get.call_count,2)
    def test_all_history_button(self):
        x=Mock(); x.collect.return_value=([],0,False)
        b=Bot('fake',7,x,8); b.call=Mock(); b.send=Mock()
        msg={'chat':{'id':7,'type':'private'},'from':{'id':7},'text':'@exemplo','message_id':1}
        b.handle({'message':msg})
        keyboard=b.send.call_args.kwargs['reply_markup']['inline_keyboard']
        self.assertEqual(keyboard[-1],[{'text':'Todas as publicações do perfil','callback_data':'collect:all:exemplo'}])
        b.handle({'callback_query':{'id':'c','from':{'id':7},'message':msg,'data':'collect:all:exemplo'}})
        x.collect.assert_called_once_with('exemplo',ALL_HISTORY,40)
        self.assertEqual(b.call.call_args.args[0],'sendDocument')
    def test_history_over_ten_pages(self):
        x=XClient('fake')
        pages=[{'data':[{'id':str(i+100),'attachments':{'media_keys':['v']}}], 'includes':PAGE['includes'], 'meta':{'next_token':str(i+1)} if i<14 else {}} for i in range(15)]
        x.get=Mock(side_effect=[{'data':{'id':'7'}},*pages])
        rows,n,partial=x.collect('exemplo',ALL_HISTORY,40)
        self.assertEqual((len(rows),n,partial),(15,15,False))
        self.assertEqual(x.get.call_count,16)
    def test_partial_on_api_failure(self):
        x=XClient('fake'); x.get=Mock(side_effect=[{'data':{'id':'7'}},{**PAGE,'meta':{'next_token':'a'}},ApiError('Créditos insuficientes')])
        rows,n,partial=x.collect('exemplo',ALL_HISTORY,40)
        self.assertEqual((len(rows),n,partial),(1,2,True))
    def test_first_page_failure_propagates(self):
        x=XClient('fake'); x.get=Mock(side_effect=[{'data':{'id':'7'}},ApiError('Falha')])
        with self.assertRaises(ApiError): x.collect('exemplo',ALL_HISTORY,40)
    def test_bot_flow(self):
        x=Mock(); x.collect.return_value=(extract_rows(PAGE,'exemplo',set()),2,False)
        b=Bot('fake',7,x,3); b.call=Mock(); b.send=Mock()
        msg={'chat':{'id':7,'type':'private'},'from':{'id':7},'text':'@exemplo','message_id':1}
        b.handle({'message':msg}); self.assertIn('inline_keyboard', b.send.call_args.kwargs['reply_markup'])
        b.handle({'callback_query':{'id':'c','from':{'id':7},'message':msg,'data':'collect:24:exemplo'}})
        self.assertEqual(b.call.call_args.args[0],'sendDocument')
        x.collect.assert_called_once_with('exemplo',24,3)
        b.handle({'message':{**msg,'from':{'id':8}}}); x.collect.assert_called_once()
if __name__=='__main__': unittest.main()
