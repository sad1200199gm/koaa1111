# -*- coding: utf-8 -*-
"""اختبار v2.3: أزرار الرئيسية الثلاثة + العودة التلقائية بعد النهاية + لعبة ثانية نظيفة بعد الرجوع."""
import os, tempfile, time
with tempfile.TemporaryDirectory() as td:
    os.environ['COLOR_DB']=td+'/t.sqlite3';os.environ['GAME_ACCESS_KEY']='off'
    import app as a
    cap,pl,p2=a.app.test_client(),a.app.test_client(),a.app.test_client()
    r=cap.post('/api/rooms',json={'rounds':1,'seconds':30}).json;k=r['code'];url='/api/'+k
    k1,k2='1'*64,'2'*64
    assert pl.post(url+'/join/a',json={'name':'سالم','key':k1}).status_code==200
    assert p2.post(url+'/join/b',json={'name':'نورة','key':k2}).status_code==200
    ids={m['name']:m['id'] for m in cap.get(url+'/state/captain').json['members']}
    for i in ids.values():cap.post(url+'/control/accept',json={'id':i})
    assert cap.post(url+'/control/start',json={}).status_code==200
    # ١) خروج اللاعب المنظم أثناء المباراة (زر الرئيسية): يُسجّل مُزالًا ويقدر يعود — من جهازه المستقل
    assert pl.post(url+'/leave',json={}).status_code==200
    with a.db() as c:
        stored=a.get(c,k)['members']
    assert next(m for m in stored.values() if m['name']=='سالم')['status']=='removed', stored
    assert pl.post(url+'/join/a',json={'name':'سالم','key':k1}).status_code==200  # يعود بطلب جديد
    assert cap.post(url+'/control/accept',json={'id':ids['سالم']}).status_code==200  # الراجع يُقبل أثناء المباراة
    print('PLAYER-LEAVE-HOME-AND-RETURN: ok')
    # ٢) نهاية المباراة → النتيجة النهائية (العودة التلقائية للرئيسية على العميل بعد ١٠ ثوانٍ)
    with a.db(True) as c:
        row=a.get(c,k)
        if row['phase']=='count':row['deadline']=time.time()-1;a.save(c,k,row)
    assert cap.post(url+'/control/stop',json={}).status_code==200
    assert cap.post(url+'/control/end',json={}).status_code==200
    assert cap.get(url+'/state/captain').json['phase']=='final'
    print('MATCH-END-FINAL: ok (client auto-returns home after 10s countdown)')
    # ٣) إغلاق الغرفة من القائد نحو الرئيسية: الجميع يُسجّلون خارجًا
    assert cap.post(url+'/control/leave-home',json={}).status_code==200
    with a.db() as c:
        stored=a.get(c,k)['members']
    assert len(stored)==2 and all(m['status']=='removed' for m in stored.values()), stored
    # ٤) لعبة ثانية جديدة بعد الرجوع: إنشاء وانضمام وقبول وبدء بلا أي خطأ
    r2=cap.post('/api/rooms',json={'rounds':1,'seconds':30}).json;k2r=r2['code'];u2='/api/'+k2r
    assert pl.post(u2+'/join/a',json={'name':'سالم','key':k1}).status_code==200
    assert p2.post(u2+'/join/b',json={'name':'نورة','key':k2}).status_code==200
    ids2={m['name']:m['id'] for m in cap.get(u2+'/state/captain').json['members']}
    for i in ids2.values():cap.post(u2+'/control/accept',json={'id':i})
    assert cap.post(u2+'/control/start',json={}).status_code==200
    assert cap.get(u2+'/state/captain').json['phase'] in ('count','wheel','question')
    print('SECOND-GAME-AFTER-HOME: ok (fresh room, join, accept, start)')
    print('HOME-ALL-PASS')
