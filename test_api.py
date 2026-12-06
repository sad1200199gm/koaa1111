# -*- coding: utf-8 -*-
"""اختبارات API: منع القبول/النقل أثناء المباراة، إعادة قبول الراجع، تصعيد الصعوبة بعد الجولة السادسة، النقاط."""
import os, tempfile, time
with tempfile.TemporaryDirectory() as td:
    os.environ['COLOR_DB']=td+'/t.sqlite3';os.environ['GAME_ACCESS_KEY']='off'
    import app as a
    cap,pl,p2=a.app.test_client(),a.app.test_client(),a.app.test_client()
    r=cap.post('/api/rooms',json={'rounds':8,'seconds':30}).json;k=r['code'];url='/api/'+k
    key1='1'*64;key2='2'*64
    assert cap.post(url+'/control/settings',json={'rounds':8,'seconds':30}).status_code==200
    assert pl.post(url+'/join/a',json={'name':'سالم','key':key1}).status_code==200
    assert p2.post(url+'/join/b',json={'name':'نورة','key':key2}).status_code==200
    ids={m['name']:m['id'] for m in cap.get(url+'/state/captain').json['members']}
    assert cap.post(url+'/control/accept',json={'id':ids['سالم']}).status_code==200
    assert cap.post(url+'/control/accept',json={'id':ids['نورة']}).status_code==200
    # لاعب ثالث يبقى معلّقًا لاختبار المنع أثناء المباراة
    key3='3'*64
    p3=a.app.test_client()  # جهاز مستقل: pl قد قبِل سابقًا فلا ينشئ لاعبًا جديدًا
    assert p3.post(url+'/join/a',json={'name':'خالد','key':key3}).status_code==200
    ids={m['name']:m['id'] for m in cap.get(url+'/state/captain').json['members']}
    assert cap.post(url+'/control/start',json={}).status_code==200
    # بلا تفعيل الأسئلة: لا صندوق أسئلة للاعب ولا إعدادات له
    _st=pl.get(url+'/state/player').json
    assert 'qz' not in _st and 'qzCfg' not in _st
    # منع انضمام لاعب جديد أثناء المباراة
    assert a.app.test_client().post(url+'/join/a',json={'name':'جديد','key':'9'*64}).status_code==409
    def skip_count():
        with a.db(True) as c:
            row=a.get(c,k)
            if row['phase']=='count':row['deadline']=time.time()-1;a.save(c,k,row)
    skip_count()
    st=pl.get(url+'/state/player').json
    assert st['phase']=='wheel',st['phase']
    # منع قبول/نقل/قبول الكل أثناء المباراة (المعطى: لاعب معلّق حقيقي + مقبول)
    assert cap.post(url+'/control/accept',json={'id':ids['خالد']}).status_code==409
    assert cap.post(url+'/control/accept-all',json={}).status_code==409
    assert cap.post(url+'/control/move',json={'id':ids['نورة']}).status_code==409
    assert cap.post(url+'/control/accept-all',json={}).status_code==409
    print('BLOCK-ACCEPT-MIDMATCH: ok (accept/move/accept-all -> 409)')
    # إيقاف العجلة → سؤال
    assert cap.post(url+'/control/stop',json={}).status_code==200
    st=pl.get(url+'/state/player').json
    assert st['phase']=='question' and st['q']['seconds']==30, ('DEBUG', st.get('phase'), st.get('q'))
    # نقاط: إجابة صحيحة واحدة +١٥٠ (١٠٠+٥٠ أسرع)، والتكرار لا يضاعف
    ink=next(x for x,col in st['options'] if col==st['q']['color'])
    ans=pl.post(url+'/answer',json={'round':st['round'],'game':st['game'],'choice':ink}).json
    assert ans['answer']['points']==150,ans
    again=pl.post(url+'/answer',json={'round':st['round'],'game':st['game'],'choice':ink}).json
    assert again['stats']['A']['points']==150
    print('POINTS-UNIQUE: ok (150 once, duplicate keeps 150)')
    # إزالة أثناء المباراة متاحة، وإعادة انضمام الراجع تُقبل حتى أثناء المباراة
    assert cap.post(url+'/control/remove',json={'id':ids['نورة']}).status_code==200
    assert p2.post(url+'/join/b',json={'name':'نورة','key':key2}).status_code==200
    st2=p2.get(url+'/state/player').json
    assert st2['me']['status']=='pending' and st2['me']['side']=='B'
    assert cap.post(url+'/control/accept',json={'id':ids['نورة']}).status_code==200
    print('RETURNING-PLAYER-REACCEPT: ok mid-match')
    # تصعيد الصعوبة: أزمنة الجولات ١..٨ — ثبات حتى السادسة ثم تناقص
    secs=[]
    for rnd in range(1,9):
        if rnd>1:
            with a.db(True) as c:
                row=a.get(c,k)
                if row['phase']=='question':row['deadline']=time.time()-1;a.save(c,k,row)
            assert cap.post(url+'/control/next',json={}).status_code==200
        reached=None
        for _ in range(60):
            s2=pl.get(url+'/state/player').json
            if s2['phase']=='wheel':
                assert cap.post(url+'/control/stop',json={}).status_code==200;break
            skip_count();time.sleep(0.02)
        s2=pl.get(url+'/state/player').json
        assert s2['phase']=='question',s2['phase']
        secs.append(s2['q']['seconds'])
    # التدرج: أربعة مستويات (سهل ٣٠، متوسط ٢٥، صعب ٢٠، خبير ١٦ ثم يثبت) — وبعد الجولة السادسة تصعيد: كل جولة أقصر
    assert secs[:4]==[30,25,20,16],secs
    assert secs[7]<secs[6]<secs[0],secs
    print('DIFFICULTY-CLIMB-AFTER-ROUND-6: ok',secs)
    # النتيجة النهائية بعد الجولة الثامنة
    with a.db(True) as c:
        row=a.get(c,k)
        if row['phase']=='question':row['deadline']=time.time()-1;a.save(c,k,row)
    assert cap.post(url+'/control/next',json={}).status_code==200
    fin=cap.get(url+'/state/captain').json
    assert fin['phase']=='final' and fin['stats']['A']['points']==150,fin
    print('API-ALL-PASS: gating, returning player, difficulty climb, final result')
