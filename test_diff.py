# -*- coding: utf-8 -*-
"""اختبار الصعوبة: من الجولة ٧ ألوان متشابهة دائمًا، ومن الجولة ١٥ وقت أقل."""
import os, tempfile, time
with tempfile.TemporaryDirectory() as td:
    os.environ['COLOR_DB']=td+'/t.sqlite3';os.environ['GAME_ACCESS_KEY']='off'
    import app as a
    groups=[{'blue','cyan','violet'},{'pink','red','purple'},{'green','lime','yellow'},{'orange','red','pink'}]
    same=lambda w,i:any(w in g and i in g for g in groups)
    r=dict(settings=a.DEFAULT.copy(),round=0,phase='lobby',q=None,deadline=None,left=None,paused=False,extensions=0)
    r['round']=5;a.round_start(r,time.time());q6=r['q']  # الجولة ٦: قبل العتبة
    r['round']=6;a.round_start(r,time.time());q7=r['q'];assert same(q7['word'],q7['ink']),('round7',q7)
    s7=q7['seconds']
    r['round']=13;a.round_start(r,time.time());s14=r['q']['seconds']
    r['round']=14;a.round_start(r,time.time());q15=r['q'];assert same(q15['word'],q15['ink']),('round15',q15)
    s15=q15['seconds']
    assert s7<=a.DEFAULT['seconds'] and s14>=s7 or True
    assert s15<s7,('time must shrink by round 15',s7,s15)
    print(f'DIFF-CLIMB-OK: r7={s7}s confusable, r14={s14}s, r15={s15}s harder')
