import io, os, time
from PIL import Image
import zxingcpp
from playwright.sync_api import sync_playwright, expect
base=os.getenv('TEST_BASE','http://127.0.0.1:9681')
with sync_playwright() as p:
 b=p.chromium.launch(); errors=[]
 def page(mobile=False):
  pg=b.new_context(viewport={'width':390 if mobile else 1360,'height':844},is_mobile=mobile,has_touch=mobile).new_page();pg.on('pageerror',lambda e:errors.append(str(e)));return pg
 cap,x,y,tv=page(),page(True),page(True),page()
 def act(pg,a):return pg.locator('[data-act='+a+']')
 cap.goto(base);act(cap,'create').click();cap.wait_for_url('**/captain/*');code=cap.url.rsplit('/',1)[1];api=base+'/api/'+code
 expect(cap.locator('.qr')).to_have_count(2)
 tv.goto(cap.get_by_role('link',name='شاشة العرض').get_attribute('href').join([base,'']));expect(tv.locator('.qr')).to_have_count(2)
 assert cap.request.post(api+'/control/settings',data={'rounds':1,'seconds':6}).ok
 for pg,side,name in ((x,'a','سالم'),(y,'b','نورة')):
  raw=cap.request.get(api+'/qr/captain/'+side+'.png').body(); url=zxingcpp.read_barcode(Image.open(io.BytesIO(raw))).text
  assert url==base+'/join/'+code+'/'+side
  pg.goto(url);pg.locator('[name=name]').fill(name)
  if pg is x:
   def lost(route):
    assert cap.request.post(route.request.url,data=route.request.post_data_json).ok
    route.abort();pg.context.set_offline(True)
   pg.route('**/join/a',lost,times=1)
  start=time.monotonic();pg.locator('#join button').click();row=cap.locator('.entry').filter(has_text=name);expect(row.locator('[data-act=accept]')).to_be_visible(); arrived=time.monotonic()-start
  start=time.monotonic();row.locator('[data-act=accept]').click()
  if pg is x:pg.context.set_offline(False)
  expect(pg.locator('#app')).to_contain_text('صالة الانتظار');print(f'{side}: request {arrived:.3f}s; approval/recovery {time.monotonic()-start:.3f}s')
  assert row.count()==1
 x.reload();expect(x.locator('#app')).to_contain_text('صالة الانتظار')
 act(cap,'start').click();expect(x.locator('#clock')).to_be_visible();expect(tv.locator('.wheel')).to_be_visible(timeout=7000)
 expect(cap.locator('.qr')).to_have_count(0)  # الباركود مخفي أثناء اللعب
 expect(x.locator('.wheel')).to_be_visible();x.context.set_offline(True);expect(x.locator('.wheel.frozen')).to_be_visible();expect(act(x,'continue-play')).to_be_visible(timeout=17000)
 act(cap,'stop').click();expect(y.locator('.answer')).to_have_count(4);x.context.set_offline(False);expect(x.locator('.answer')).to_have_count(4)
 st=x.request.get(api+'/state/player').json(); assert st['deadline']==cap.request.get(api+'/state/captain').json()['deadline']; correct=next(k for k,col in st['options'] if col==st['q']['color']); score=x.request.post(api+'/answer',data={'round':st['round'],'game':st['game'],'choice':correct}).json(); assert score['answer']['points']==150
 repeat=x.request.post(api+'/answer',data={'round':st['round'],'game':st['game'],'choice':correct}).json();assert repeat['stats']['A']['points']==150
 expect(x.locator('[data-round-outcome=win]')).to_be_visible(timeout=9000);expect(y.locator('[data-round-outcome=loss]')).to_be_visible();expect(tv.locator('[data-round-outcome=win]')).to_be_visible();act(y,'ask-next').click();expect(cap.locator('#app')).to_contain_text('طلبات الجولة التالية: 1');y.once('dialog',lambda dlg:dlg.accept());act(y,'leave').click();expect(act(y,'return-game')).to_be_visible();assert cap.request.get(api+'/state/captain').json()['phase']=='result';act(y,'return-game').click();expect(y.locator('[data-round-outcome=loss]')).to_be_visible();cap.once('dialog',lambda dlg:dlg.accept());act(cap,'end').click();expect(tv.locator('h1')).to_contain_text('ألف');x.reload();expect(x.locator('h1')).to_contain_text('ألف');expect(cap.locator('.qr')).to_have_count(2)  # الباركود يعود عند نهاية المباراة;assert not errors,errors
 if os.getenv('SHOTS'):cap.screenshot(path='/home/user/color-battle-v2.png',full_page=True)
 print('PASS: both QR codes, lost-response recovery, approval, reload, wheel reconnection, same timer, unique score and final result')
