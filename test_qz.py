# -*- coding: utf-8 -*-
"""اختبار أسئلة القائد العشوائية: مخفية حتى التفعيل، سؤال اللون السابق، أسئلة بنك القائد، جواب واحد، نقاط."""
import os, tempfile, time
with tempfile.TemporaryDirectory() as td:
    os.environ['COLOR_DB']=td+'/t.sqlite3';os.environ['GAME_ACCESS_KEY']='off'
    import app as a
    cap,pl,p2=a.app.test_client(),a.app.test_client(),a.app.test_client()
    r=cap.post('/api/rooms',json={'rounds':2,'seconds':10}).json;k=r['code'];url='/api/'+k
    k1,k2='1'*64,'2'*64
    assert pl.post(url+'/join/a',json={'name':'سالم','key':k1}).status_code==200
    assert p2.post(url+'/join/b',json={'name':'نورة','key':k2}).status_code==200
    ids={m['name']:m['id'] for m in cap.get(url+'/state/captain').json['members']}
    for i in ids.values():cap.post(url+'/control/accept',json={'id':i})
    # ١) قبل التفعيل: لاعب ما فيه بطاقة أسئلة ولا إعدادات
    st0=pl.get(url+'/state/player').json
    assert 'qz' not in st0 and 'qzCfg' not in st0
    # ٢) القائد يفعّل: يحدد البداية من الجولة ١ وسؤال بين الجولات، ويضيف بنكه
    assert cap.post(url+'/control/qz',json={'on':True,'start':1,'count':2}).status_code==200
    assert cap.post(url+'/control/qz',json={'q':'وش اسمك الكامل؟','a':'سالم'}).status_code==200
    capst=cap.get(url+'/state/captain').json
    assert capst['qzCfg']['on'] is True and len(capst['qzCfg']['bank'])==1
    # اللاعب بعد التفعيل: يرى صندوق الأسئلة (فارغ قبل أول جولة) ولا يرى أبدًا إعدادات ولا جوابًا
    st1=pl.get(url+'/state/player').json
    assert 'qzCfg' not in st1 and 'answers' not in st1.get('qz',{})
    # ٣) بدء اللعبة: الجولة الأولى (العد ثم العجلة ثم السؤال)
    assert cap.post(url+'/control/start',json={}).status_code==200
    with a.db(True) as c:
        row=a.get(c,k)
        if row['phase']=='count':row['deadline']=time.time()-1;a.save(c,k,row)
    assert cap.post(url+'/control/stop',json={}).status_code==200
    st=pl.get(url+'/state/player').json
    ink=next(x for x,col in st['options'] if col==st['q']['color'])
    pl.post(url+'/answer',json={'round':st['round'],'game':st['game'],'choice':ink})
    with a.db(True) as c:
        row=a.get(c,k)
        if row['phase']=='question':row['deadline']=time.time()-1;a.save(c,k,row)
    # ٤) نتيجة الجولة الأولى: سؤال اللون السابق موجود للاعب بلا جواب، والقائد يرى الجواب الصحيح
    st2=pl.get(url+'/state/player').json
    assert st2['phase']=='result' and st2['qz']['round']==1 and len(st2['qz']['qs'])==2,st2.get('qz')
    assert all('answer' not in q for q in st2['qz']['qs'])
    capst=cap.get(url+'/state/captain').json
    answers=capst['qz']['answers']
    auto_q=next(q for q in st2['qz']['qs'] if 'لون الخط' in q['text'])
    prev_ink=next(l['ink'] for l in capst['log'] if l['round']==1)
    assert answers[str(auto_q['id'])]==a.AR_COLOR[prev_ink],(answers,prev_ink)
    # ٥) إجابة اللاعب الصحيحة: نقاط مرة واحدة، والتكرار مرفوض
    ans=pl.post(url+'/qz-answer',json={'round':1,'game':1,'qid':auto_q['id'],'text':'  '+answers[str(auto_q['id'])]+'  '}).json
    assert ans['me']['correct']==2,ans.get('me')  # ١ من جولة الألوان + ١ من سؤال القائد
    again=pl.post(url+'/qz-answer',json={'round':1,'game':1,'qid':auto_q['id'],'text':answers[str(auto_q['id'])]})
    assert again.status_code==409
    # إجابة خاطئة على سؤال البنك: صفر نقاط ومرة واحدة
    bank_q=next(q for q in st2['qz']['qs'] if 'لون الخط' not in q['text'])
    wrong=pl.post(url+'/qz-answer',json={'round':1,'game':1,'qid':bank_q['id'],'text':'جواب غلط'}).json
    assert wrong['me']['correct']==2 and wrong['me']['wrong']==1
    # القائد يرى نتائج الإجابات بأسمائها (عرض اللاعب بلا نتائج الآخرين)
    capst=cap.get(url+'/state/captain').json
    assert len(capst['qz']['results'])==2
    # ٦) الجولة الثانية: الصندوق يتقفل (أسئلة مرة كل جولة) ثم يعود بنتيجتها
    assert cap.post(url+'/control/next',json={}).status_code==200
    st3=pl.get(url+'/state/player').json
    assert 'qz' not in st3 or st3['qz']['round']==2,st3.get('qz')
    print('QZ-ALL-PASS: hidden until toggle, previous-color from server log, bank q&a, one answer each, points, captain results view')
