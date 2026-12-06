# -*- coding: utf-8 -*-
"""اختبار زر السؤال العشوائي: بنك ١٠٠، بلا تكرار حتى نفادها، الجواب مخفي للاعب، جواب واحد، تصحيح بالخادم."""
import os, tempfile, time
with tempfile.TemporaryDirectory() as td:
    os.environ['COLOR_DB']=td+'/t.sqlite3';os.environ['GAME_ACCESS_KEY']='off'
    import app as a
    from qz_bank import QZ_BANK
    assert len(QZ_BANK)==100 and all(len(q)==2 and q[0].strip() and q[1].strip() for q in QZ_BANK)
    cap,pl,p2=a.app.test_client(),a.app.test_client(),a.app.test_client()
    r=cap.post('/api/rooms',json={'rounds':1,'seconds':10}).json;k=r['code'];url='/api/'+k
    k1,k2='1'*64,'2'*64
    assert pl.post(url+'/join/a',json={'name':'سالم','key':k1}).status_code==200
    assert p2.post(url+'/join/b',json={'name':'نورة','key':k2}).status_code==200
    ids={m['name']:m['id'] for m in cap.get(url+'/state/captain').json['members']}
    for i in ids.values():cap.post(url+'/control/accept',json={'id':i})
    # ١) في اللوبي: الزر غير متاح (٤٠٩) — السؤال بعد بدء اللعب فقط
    assert cap.post(url+'/control/qz-random',json={}).status_code==409
    assert cap.post(url+'/control/start',json={}).status_code==200
    with a.db(True) as c:
        row=a.get(c,k)
        if row['phase']=='count':row['deadline']=time.time()-1;a.save(c,k,row)  # تجاوز العد
    st0=pl.get(url+'/state/player').json
    assert 'qzLive' not in st0  # بلا سؤال قبل ضغطة القائد
    # ٢) ضغطة القائد: سؤال واحد يظهر للاعب بنصه فقط، والجواب للقائد حصريًا
    assert cap.post(url+'/control/qz-random',json={}).status_code==200
    capst=cap.get(url+'/state/captain').json
    plst=pl.get(url+'/state/player').json
    assert capst['qzLive']['text']==QZ_BANK[capst['qzLive']['idx']][0]
    assert capst['qzLive']['answer']==QZ_BANK[capst['qzLive']['idx']][1]
    assert plst['qzLive']['idx']==capst['qzLive']['idx'] and 'answer' not in plst['qzLive'] and 'results' not in plst['qzLive']
    # ٣) إجابة اللاعب: صحيحة تُحتسب مرة، التكرار مرفوض، الخطأ يُصحح بالخادم
    idx=capst['qzLive']['idx'];ans_txt=QZ_BANK[idx][1]
    v1=pl.post(url+'/qz-live-answer',json={'text':ans_txt}).json
    assert v1['me']['correct']==1,v1.get('me')
    dup=pl.post(url+'/qz-live-answer',json={'text':ans_txt})
    assert dup.status_code==409
    v2=p2.post(url+'/qz-live-answer',json={'text':'جواب غلط خالص'}).json
    assert v2['me']['wrong']==1 and v2['me']['correct']==0
    capst=cap.get(url+'/state/captain').json
    assert len(capst['qzLive']['results'])==2
    # ٤) بلا تكرار: ١٠١ ضغطة تغطي الـ١٠٠ كلها ثم تبدأ دورة جديدة
    seen={idx}
    for _ in range(100):
        a.HITS.clear()  # تجاوز حد معدل الضغط في اختبار النُفاد (نفس العملية)
        assert cap.post(url+'/control/qz-random',json={}).status_code==200
        with a.db(True) as c:seen.add(a.get(c,k)['qzLive']['idx'])
    assert len(seen)==100,('repeats!',100-len(seen))
    # ٥) السؤال الحي ينتهي مع نهاية المباراة (العجلة → سؤال → إنهاء وقته → next)
    a.HITS.clear()
    assert cap.post(url+'/control/stop',json={}).status_code==200
    with a.db(True) as c:
        row=a.get(c,k)
        if row['phase']=='question':row['deadline']=time.time()-1;a.save(c,k,row)
    a.HITS.clear()
    assert cap.post(url+'/control/next',json={}).status_code==200
    assert 'qzLive' not in pl.get(url+'/state/player').json  # ينتهي مع النتيجة النهائية
    print('QZRAND-ALL-PASS: lobby-blocked, player answer hidden, one answer each, 100 unique then reset, clears at final')
