import hashlib, io, json, os, re, secrets, sqlite3, time
from contextlib import contextmanager
from pathlib import Path
from flask import Flask, jsonify, request, send_file
import qrcode

app=Flask(__name__); app.config['MAX_CONTENT_LENGTH']=4096
HOME=Path(__file__).resolve().parent
DB=os.getenv('COLOR_DB',str(HOME/'color-v2.sqlite3'))
Path(DB).parent.mkdir(parents=True,exist_ok=True)
@contextmanager
def db(write=False):
 c=sqlite3.connect(DB,timeout=4,isolation_level=None)
 try:
  if write:c.execute('BEGIN IMMEDIATE')
  yield c
  if write:c.commit()
 except BaseException:
  if write:c.rollback()
  raise
 finally:c.close()
with db() as c:
 c.execute('PRAGMA journal_mode=WAL')
 c.execute('CREATE TABLE IF NOT EXISTS room(code TEXT PRIMARY KEY, body TEXT NOT NULL)')
COLORS={'red':'#ff5574','blue':'#598cff','green':'#42e9a1','yellow':'#ffdb61','purple':'#c17dff','orange':'#ff944e','pink':'#ff87be','cyan':'#48dcec','lime':'#a4e36f','violet':'#9a83ff'}
AR_COLOR={'red':'أحمر','blue':'أزرق','green':'أخضر','yellow':'أصفر','purple':'أرجواني','orange':'برتقالي','pink':'وردي','cyan':'سماوي','lime':'ليموني','violet':'بنفسجي'}
LEVEL=['easy','medium','hard','expert']
try:from qz_bank import QZ_BANK
except ImportError:QZ_BANK=[]
DEFAULT={'rounds':4,'seconds':15,'points':100,'limit':24,'level':'progressive','a':'','b':'','auto':False}

def hashkey(x):return hashlib.sha256(x.encode()).hexdigest()
BUCKETS={'login':(10,300),'create':(6,300),'control':(90,60),'answer':(120,60),'join':(60,60),'other':(240,60)}
HITS={}
def throttled(bucket='other'):
 # حد معدل لكل عنوان (أول عنوان في X-Forwarded-For خلف بروكسي Render)
 limit,per=BUCKETS.get(bucket,BUCKETS['other'])
 fwd=request.headers.get('X-Forwarded-For','')
 ip=(fwd.split(',')[0].strip() if fwd else request.remote_addr) or '?'
 now=time.time()
 q=[t for t in HITS.setdefault(bucket,{}).setdefault(ip,[]) if now-t<per]
 HITS[bucket][ip]=q
 if len(q)>=limit:return True
 q.append(now);return False
def get(c,k):
 row=c.execute('SELECT body FROM room WHERE code=?',(k,)).fetchone()
 return json.loads(row[0]) if row else None
def save(c,k,r):
 r['rev']+=1;r['lastActive']=time.time();c.execute('UPDATE room SET body=? WHERE code=?',(json.dumps(r,ensure_ascii=False),k))
def room_gc(max_idle=3600):
 # تنظيف تلقائي: حذف الغرف الخاملة (بلا لاعبين نشطين) الأقدم من ساعة
 now=time.time();removed=0
 with db(True) as c:
  stale=[]
  for code,body in c.execute('SELECT code,body FROM room').fetchall():
   try:r=json.loads(body)
   except ValueError:stale.append((code,));continue
   active=[m for m in r.get('members',{}).values() if m.get('status') in ('pending','accepted')]
   if not active and now-r.get('lastActive',now)>max_idle:stale.append((code,))
  if stale:
   c.executemany('DELETE FROM room WHERE code=?',stale);removed=len(stale)
 if removed:app.logger.info('room-gc: removed %d stale rooms',removed)
 return removed
def error(k,status=400): return jsonify(error=k),status
def tok(k,role):return request.cookies.get('cb2_'+role+'_'+k,'')
def authorized(k,r,role):
 if role in ('captain','tv'):return bool(tok(k,role) and secrets.compare_digest(hashkey(tok(k,role)),r[role]))
 if role=='player':return bool(tok(k,role) and hashkey(tok(k,role)) in r['members'])
 return False
def cookie(resp,k,role,key):
 resp.set_cookie('cb2_'+role+'_'+k,key,httponly=True,samesite='Lax',secure=request.is_secure or os.getenv('COOKIE_SECURE')=='1',max_age=30*86400);return resp

def round_start(r,now):
 s=r['settings']; n=r['round']+1; d=min(n-1,3) if s['level']=='progressive' else LEVEL.index(s['level'])
 pal=list(COLORS)[:4+d*2]; rng=secrets.SystemRandom()
 confusable=[['blue','cyan','violet'],['pink','red','purple'],['green','lime','yellow'],['orange','red','pink']]
 ink,word=rng.sample(rng.choice(confusable) if (d==3 or n>6) else pal,2)
 options=[ink,word,*rng.sample([x for x in pal if x not in (ink,word)],2)];rng.shuffle(options)
 secs=max(3,round(s['seconds']*[1,.82,.66,.52][d]))
 if n>6:secs=max(3,round(secs*max(.55,1-.05*(n-6))))  # تصعيد بعد الجولة السادسة
 if n>14:secs=max(3,round(secs*.7))  # من الجولة الخامسة عشرة: أصعب (وقت أقل مع ألوان متشابهة)
 r.update(round=n,phase='count',deadline=now+5,paused=False,left=None,extensions=0,q={'ink':ink,'word':word,'options':options,'level':LEVEL[d],'seconds':secs,'answers':{},'next_requests':[]})
 r['qzSet']=None  # أسئلة بين الجولات تُنشأ عند إغلاق كل جولة
 r['qzLive']=None  # السؤال العشوائي ينتهي مع بدء الجولة التالية
def due(r,now): return not r['paused'] and r['deadline'] is not None and now>=r['deadline']
def advance(r,now):
 if not due(r,now):return False
 phase=r['phase']
 if phase=='count':r.update(phase='wheel',deadline=None)
 elif phase=='question':r.update(phase='result',deadline=now+5 if r['settings']['auto'] else None);log_round(r);maybe_qz(r)
 elif phase=='result':
  if r['round']<r['settings']['rounds']:round_start(r,now)
  else:r['qzLive']=None;r.update(phase='final',deadline=None)
 else:return False
 return True

def view(k,r,role,member=None):
 me=member or r['members'].get(hashkey(tok(k,'player'))) if role=='player' else None
 public=lambda m:dict(id=m['id'],name=m['name'],side=m['side'],status=m['status'],points=m['points'],
  correct=m.get('correct',0),wrong=m.get('wrong',0),fast=m.get('fast',0))
 v={'rev':r['rev'],'now':time.time()}
 if me:v['me']=public(me)
 if me and me['status']!='accepted':return v
 v.update({n:r[n] for n in ('phase','deadline','left','paused','round','game','settings','stats','extensions')})
 v['members']=[public(m) for m in r['members'].values() if m['status']=='accepted' or role=='captain' and m['status']=='pending']
 if r['q'] and r['phase'] in ('question','result','final'):
  q=r['q'];v['q']={'word':q['word'],'color':COLORS[q['ink']],'level':q['level']}
  if role=='player':
   v['answer']=q['answers'].get(str(me['id']))
   v['q']['seconds']=q['seconds']
   if r['phase']=='question':
    opts=sorted(q['options'],key=lambda x:hashkey(f'{k}:{r["game"]}:{r["round"]}:{me["id"]}:{x}'));v['options']=[[x,COLORS[x]] for x in opts]
  if r['phase']!='question':v['q']['ink']=q['ink']
 ql=r.get('qzLive')
 if ql and QZ_BANK:
  v['qzLive']={'idx':ql['idx'],'text':QZ_BANK[ql['idx']][0]}
  if role=='captain':
   v['qzLive']['answer']=QZ_BANK[ql['idx']][1]
   v['qzLive']['results']=[dict(name=x['name'],side=x['side'],correct=x['correct'],points=x['points']) for x in ql['results'].values()]
  if role=='player' and me and str(me['id']) in ql['results']:v['qzLive']['mine']=ql['results'][str(me['id'])]['correct']
 qzs=r.get('qzSet')
 if qzs:
  v['qz']=dict(round=qzs['round'],qs=[dict(id=q['id'],text=q['text']) for q in qzs['qs']])
  if role=='captain':
   v['qz']['answers']={q['id']:q['answer'] for q in qzs['qs']}
   v['qz']['results']=[dict(name=x['name'],side=x['side'],qid=x['qid'],correct=x['correct'],points=x['points']) for x in qzs['results'].values()]
  if role=='player' and me:v['qzMine']={x['qid']:x['correct'] for x in qzs['results'].values() if x['uid']==me['id']}
 if role=='captain':
  _qz=r.get('qz') or dict(on=False,start=1,count=1,bank=[])
  v['qzCfg']={n:_qz.get(n,_d) for n,_d in (('on',False),('start',1),('count',1),('bank',[]))}
 if role in ('captain','player'):v['log']=r.get('log',[])[-12:]
 if r['phase']=='result' and r['q']:
  scores={side:sum(a['points'] for a in r['q']['answers'].values() if a.get('side')==side) for side in 'AB'}
  v['roundResult']={'scores':scores,'winner':None if scores['A']==scores['B'] else max(scores,key=scores.get)}
  wanted=r['q'].get('next_requests',[])
  if me:v['nextRequested']=me['id'] in wanted
  if role=='captain':v['nextCount']=sum(m['id'] in wanted and m['status']=='accepted' for m in r['members'].values())
 return v

def stats():return {s:dict(points=0,correct=0,wrong=0,fast=0) for s in 'AB'}
def log_round(r):
 q=r['q'];scores={side:sum(x['points'] for x in q['answers'].values() if x.get('side')==side) for side in 'AB'}
 r.setdefault('log',[]).append(dict(game=r['game'],round=r['round'],level=q['level'],word=q['word'],ink=q['ink'],
  scores=scores,winner=None if scores['A']==scores['B'] else max(scores,key=scores.get),
  answers=[dict(name=next((m['name'] for m in r['members'].values() if m['id']==int(u)),'؟'),correct=x['correct'],points=x['points'],bonus=x['bonus']) for u,x in q['answers'].items()],
  at=time.time()))
 del r['log'][:-60]
def maybe_qz(r):
 # أسئلة القائد بين الجولات: تعمل فقط بعد تفعيل القائد ومن الجولة التي حددها
 qz=r.get('qz') or {}
 if not qz.get('on') or r['round']<qz.get('start',1) or qz.get('count',1)<1:return
 qs=[];last=[l for l in r.get('log',[]) if l.get('game')==r['game'] and l.get('round')==r['round']]
 if last:qs.append(dict(id=1,text=f'وش كان لون الخط في الجولة {r["round"]}؟',answer=AR_COLOR.get(last[-1]['ink'],last[-1]['ink'])))
 bank=qz.get('bank',[]);idx=qz.get('idx',0)
 while len(qs)<qz.get('count',1) and bank:
  b=bank[idx%len(bank)];qs.append(dict(id=len(qs)+1,text=b['q'],answer=b['a']));idx+=1
 qz['idx']=idx;r['qz']=qz
 r['qzSet']=dict(round=r['round'],game=r['game'],qs=qs,results={}) if qs else None
@app.before_request
def guard():
 if request.method=='POST':
  if not request.is_json:return error('invalid',415)
  origin=request.headers.get('Origin'); base=os.getenv('PUBLIC_BASE_URL','').rstrip('/')
  if origin and origin not in (base,'https://'+request.host,'http://'+request.host):return error('forbidden',403)
@app.after_request
def headers(resp):
 resp.headers['X-Content-Type-Options']='nosniff';resp.headers['Referrer-Policy']='no-referrer';resp.headers['X-Frame-Options']='DENY'
 resp.headers['Content-Security-Policy']="default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; connect-src 'self'; base-uri 'none'; form-action 'self'"
 resp.headers['Permissions-Policy']='camera=(), microphone=(), geolocation=()';resp.headers['Cross-Origin-Opener-Policy']='same-origin'
 if request.path.startswith('/api/'):resp.headers['Cache-Control']='no-store'
 return resp
@app.errorhandler(sqlite3.OperationalError)
def db_busy(exc):
 app.logger.warning('Database operation unavailable: %s',exc);return error('busy',503)
@app.get('/')
@app.get('/<any(captain,tv,join):role>/<code>')
@app.get('/join/<code>/<any(a,b):team>')
def page(role=None,code=None,team=None):return send_file(HOME/'index.html',max_age=0)
@app.get('/health')
def health():
 with db() as c:c.execute('SELECT 1 FROM room LIMIT 1').fetchone()
 return 'ok'
@app.post('/api/rooms')
def create():
 if throttled('create'):return error('fast',429)
 cap,tv=secrets.token_urlsafe(32),secrets.token_urlsafe(24)
 r=dict(captain=hashkey(cap),tv=hashkey(tv),rev=1,phase='lobby',round=0,game=1,deadline=None,left=None,paused=False,extensions=0,settings=DEFAULT.copy(),stats=stats(),q=None,members={},seq=0,qz=dict(on=False,start=1,count=1,bank=[],idx=0),qzSet=None)
 with db(True) as c:
  while True:
   k=''.join(secrets.choice('ABCDEFGHJKMNPQRSTUVWXYZ23456789') for _ in range(8))
   if not get(c,k):break
  c.execute('INSERT INTO room VALUES (?,?)',(k,json.dumps(r)))
 return cookie(jsonify(code=k,tv=tv),k,'captain',cap)
@app.get('/api/<k>/state/<role>')
def state(k,role):
 with db() as c:r=get(c,k)
 if not r:return error('not_found',404)
 if not authorized(k,r,role):return error('forbidden',403)
 if due(r,time.time()):
  with db(True) as c:
   r=get(c,k)
   if advance(r,time.time()):save(c,k,r)
 if request.args.get('rev',type=int)==r['rev']:return jsonify(rev=r['rev'],now=time.time())
 return jsonify(view(k,r,role))
@app.post('/api/<k>/tv')
def screen(k):
 d=request.get_json(silent=True);key=d.get('key') if isinstance(d,dict) else None
 with db() as c:r=get(c,k)
 if not r or not isinstance(key,str) or not secrets.compare_digest(hashkey(key),r['tv']):return error('forbidden',403)
 return cookie(jsonify(ok=True),k,'tv',key)
@app.get('/api/<k>/qr/<role>/<any(a,b):side>.png')
def qr(k,role,side):
 with db() as c:r=get(c,k)
 if not r or role not in ('tv','captain') or not authorized(k,r,role):return error('forbidden',403)
 base=(os.getenv('PUBLIC_BASE_URL') or os.getenv('RENDER_EXTERNAL_URL') or request.host_url).rstrip('/')
 f=io.BytesIO();qrcode.make(f'{base}/join/{k}/{side}').save(f,format='PNG');f.seek(0);return send_file(f,mimetype='image/png')
@app.post('/api/<k>/join')
@app.post('/api/<k>/join/<any(a,b):side>')
def join(k,side=None):
 d=request.get_json(silent=True)
 if not isinstance(d,dict):return error('invalid')
 if throttled('join'):return error('fast',429)
 key,name=d.get('key'),d.get('name')
 team=side.upper() if side else d.get('side')
 if not isinstance(key,str) or not re.fullmatch('[a-f0-9]{64}',key) or not isinstance(name,str) or not 1<=len(name.strip())<=24 or team not in ('A','B','auto'):return error('invalid')
 with db(True) as c:
  r=get(c,k)
  if not r:return error('not_found',404)
  h=hashkey(key); existing=r['members'].get(h); previous=r['members'].get(hashkey(tok(k,'player')))
  # المعلّق والمقبول فقط يُرجَعون لجلستهم فورًا؛ المُزال/المرفوض يفتح طلب انضمام جديد
  if existing and existing['status'] in ('pending','accepted'):return cookie(jsonify(view(k,r,'player',existing)),k,'player',key)
  if previous and previous['status'] in ('accepted','pending'):
   # إعادة إرسال بنفس الجلسة: idempotent بلا تدوير ولا تصفير الحالة (يمنع سبق القبول بأ retry)
   return cookie(jsonify(view(k,r,'player',previous)),k,'player',tok(k,'player'))
  if r['phase']!='lobby' and not previous:return error('closed',409)
  active=[m for m in r['members'].values() if m['status'] in ('pending','accepted')]
  if len(active)>=r['settings']['limit'] or len(r['members'])>=256 and not previous:return error('full',409)
  if team=='auto':team='A' if sum(m['side']=='A' for m in active)<=len(active)/2 else 'B'
  if previous:
   # إعادة انضمام (مُزال/مرفوض): تُدارَر الجلسة بمفتاح جديد يُسلَّم في كوكي رد الانضمام
   m=r['members'].pop(hashkey(tok(k,'player')));m.update(name=name.strip(),side=team,status='pending',returning=True)
   ntok=secrets.token_hex(32);r['members'][hashkey(ntok)]=m;save(c,k,r)
   return cookie(jsonify(view(k,r,'player',m)),k,'player',ntok)
  else:
   r['seq']+=1;m=dict(id=r['seq'],name=name.strip(),side=team,status='pending',points=0,correct=0,wrong=0,fast=0)
   r['members'][h]=m;save(c,k,r)
 return cookie(jsonify(view(k,r,'player',m)),k,'player',key)
@app.post('/api/<k>/leave')
def leave(k):
 # خروج اللاعب المنظم نحو الرئيسية: يُسجّل مُزالًا ويقدر يعيد الانضمام لاحقًا
 with db(True) as c:
  r=get(c,k)
  if not r:return error('not_found',404)
  m=r['members'].get(hashkey(tok(k,'player')))
  if m and m['status'] in ('pending','accepted'):m['status']='removed';save(c,k,r)
 return jsonify(ok=True)
@app.post('/api/<k>/control/<act>')
def control(k,act):
 d=request.get_json(silent=True)
 if not isinstance(d,dict):return error('invalid')
 if throttled('control'):return error('fast',429)
 with db(True) as c:
  r=get(c,k)
  if not r or not authorized(k,r,'captain'):return error('forbidden',403)
  now=time.time()
  if advance(r,now):save(c,k,r)
  p=r['phase']; s=r['settings']
  if act in ('accept','reject','remove','move'):
   i=d.get('id');m=next((m for m in r['members'].values() if type(i) is int and m['id']==i),None)
   if not m:return error('not_found',404)
   target={'accept':'accepted','reject':'rejected','remove':'removed'}.get(act)
   if target and m['status']==target:return jsonify(view(k,r,'captain'))
   if act in ('accept','reject') and p!='lobby' and not m.get('returning'):return error('unavailable',409)  # لا قبول أثناء المباراة
   if act=='move' and p!='lobby':return error('unavailable',409)  # النقل قبل بدء المباراة فقط
   if m['status']!=('pending' if act in ('accept','reject') else 'accepted'):return error('unavailable',409)
   if target:
    m['status']=target
   else:m['side']='B' if m['side']=='A' else 'A'
  elif act=='accept-all' and p=='lobby':
   for m in r['members'].values():
    if m['status']=='pending':m['status']='accepted'
  elif act=='settings' and p=='lobby':
   ns=s|{x:d[x] for x in s if x in d}
   if any(type(ns[f]) is not int or not lo<=ns[f]<=hi for f,lo,hi in [('rounds',1,30),('seconds',5,90),('points',1,10000),('limit',2,24)]):return error('invalid')
   if ns['level'] not in (*LEVEL,'progressive') or type(ns['auto']) is not bool or any(not isinstance(ns[x],str) or len(ns[x])>24 for x in ('a','b')):return error('invalid')
   if sum(m['status'] in ('accepted','pending') for m in r['members'].values())>ns['limit']:return error('full',409)
   r['settings']=ns
  elif act=='start' and p=='lobby':
   if {m['side'] for m in r['members'].values() if m['status']=='accepted'}!={'A','B'}:return error('need_teams',409)
   round_start(r,now)
  elif act=='stop' and p=='wheel' and not r['paused']:r.update(phase='question',deadline=now+r['q']['seconds'])
  elif act=='pause' and p in ('count','wheel','question','result') and not r['paused']:r.update(paused=True,left=None if r['deadline'] is None else max(0,r['deadline']-now),deadline=None)
  elif act=='resume' and r['paused']:r.update(paused=False,deadline=None if r['left'] is None else now+r['left'],left=None)
  elif act=='extend' and p=='question' and not r['paused'] and r['extensions']<3:r['deadline']+=15;r['extensions']+=1
  elif act=='next' and p=='result' and not r['paused']:
   if r['round']<s['rounds']:round_start(r,now)
   else:r['qzLive']=None;r.update(phase='final',deadline=None)
  elif act=='end' and p not in ('lobby','final'):
   if r['q'] and r['round']>0 and (not r.get('log') or r['log'][-1]['round']!=r['round']):log_round(r)
   r['qzLive']=None;r.update(phase='final',deadline=None,paused=False,left=None)
  elif act=='leave-home':
   # القائد يغلق الغرفة نحو الرئيسية: النتيجة النهائية تُثبّت وكل اللاعبين يُسجّلون خارجًا (يقدرون يعودون)
   if p not in ('lobby','final'):r['qzLive']=None;r.update(phase='final',deadline=None,paused=False,left=None)
   for m in r['members'].values():m['status']='removed'
  elif act=='restart' and p=='final':
   r.update(phase='lobby',round=0,game=r['game']+1,stats=stats(),q=None,deadline=None,left=None,paused=False)
   for m in r['members'].values():m['points']=0;m['correct']=0;m['wrong']=0;m['fast']=0
  elif act=='qz':
   qz=r.setdefault('qz',dict(on=False,start=1,count=1,bank=[],idx=0))
   if type(d.get('on')) is bool:qz['on']=d['on']
   if type(d.get('start')) is int and 1<=d['start']<=30:qz['start']=d['start']
   if type(d.get('count')) is int and 0<=d['count']<=5:qz['count']=d['count']
   if isinstance(d.get('q'),str) and isinstance(d.get('a'),str) and d['q'].strip() and d['a'].strip() and len(qz['bank'])<50:
    qz['bank'].append(dict(q=d['q'].strip()[:200],a=d['a'].strip()[:200]))
  elif act=='qz-random' and p!='lobby':
   if not QZ_BANK:return error('unavailable',409)
   qz=r.setdefault('qz',dict(on=False,start=1,count=1,bank=[],idx=0,used=[]))
   pool=[i for i in range(len(QZ_BANK)) if i not in qz.get('used',[])]
   if not pool:qz['used']=[];pool=list(range(len(QZ_BANK)))
   pick=pool[secrets.randbelow(len(pool))];qz['used']=qz.get('used',[])+[pick]
   r['qzLive']=dict(idx=pick,round=r['round'],game=r['game'],results={})
  elif act=='qz-del':
   qz=r.setdefault('qz',dict(on=False,start=1,count=1,bank=[],idx=0))
   if type(d.get('i')) is int and 0<=d['i']<len(qz['bank']):qz['bank'].pop(d['i'])
  else:return error('unavailable',409)
  save(c,k,r);return jsonify(view(k,r,'captain'))
@app.post('/api/<k>/request-next')
def request_next(k):
 d=request.get_json(silent=True)
 if not isinstance(d,dict):return error('invalid')
 with db(True) as c:
  r=get(c,k);m=r['members'].get(hashkey(tok(k,'player'))) if r else None
  if not m or m['status']!='accepted':return error('forbidden',403)
  if advance(r,time.time()):save(c,k,r)
  if r['phase']!='result' or d.get('round')!=r['round'] or d.get('game')!=r['game']:return error('unavailable',409)
  wanted=r['q'].setdefault('next_requests',[])
  if m['id'] not in wanted:wanted.append(m['id']);save(c,k,r)
  return jsonify(view(k,r,'player'))
@app.post('/api/<k>/answer')
def answer(k):
 d=request.get_json(silent=True)
 if not isinstance(d,dict):return error('invalid')
 if throttled('answer'):return error('fast',429)
 with db(True) as c:
  r=get(c,k);m=r['members'].get(hashkey(tok(k,'player'))) if r else None
  if not m or m['status']!='accepted':return error('forbidden',403)
  now=time.time()
  if advance(r,now):save(c,k,r)
  if r['phase']!='question' or r['paused'] or d.get('round')!=r['round'] or d.get('game')!=r['game']:return error('unavailable',409)
  q=r['q'];uid=str(m['id']); choice=d.get('choice')
  if uid in q['answers']:return jsonify(view(k,r,'player'))
  if choice not in q['options']:return error('invalid')
  correct=choice==q['ink']; bonus=50 if correct and not any(a['correct'] for a in q['answers'].values()) else 0
  points=(r['settings']['points'] if correct else 0)+bonus
  q['answers'][uid]=dict(correct=correct,points=points,bonus=bonus,choice=choice,side=m['side'])
  m['points']+=points;m['correct']=m.get('correct',0)+int(correct);m['wrong']=m.get('wrong',0)+int(not correct);m['fast']=m.get('fast',0)+int(bool(bonus))
  st=r['stats'][m['side']];st['points']+=points;st['correct' if correct else 'wrong']+=1;st['fast']+=bool(bonus)
  save(c,k,r);return jsonify(view(k,r,'player'))
@app.post('/api/<k>/qz-answer')
def qz_answer(k):
 d=request.get_json(silent=True)
 if not isinstance(d,dict):return error('invalid')
 if throttled('answer'):return error('fast',429)
 with db(True) as c:
  r=get(c,k);m=r['members'].get(hashkey(tok(k,'player'))) if r else None
  if not m or m['status']!='accepted':return error('forbidden',403)
  qzs=r.get('qzSet')
  if not qzs or d.get('round')!=qzs['round'] or d.get('game')!=qzs['game'] or r['phase'] not in ('result','final'):return error('unavailable',409)
  q=next((x for x in qzs['qs'] if x['id']==d.get('qid')),None)
  if not q:return error('invalid')
  uid=str(m['id']);key=f'{uid}:{q["id"]}'
  if key in qzs['results']:return error('unavailable',409)  # جواب واحد لكل سؤال
  norm=lambda x:' '.join(str(x).split()).casefold()
  correct=bool(str(d.get('text') or '').strip()) and norm(d.get('text'))==norm(q['answer'])
  pts=r['settings']['points'] if correct else 0
  qzs['results'][key]=dict(uid=m['id'],name=m['name'],side=m['side'],qid=q['id'],correct=correct,points=pts)
  m['points']+=pts;m['correct']=m.get('correct',0)+int(correct);m['wrong']=m.get('wrong',0)+int(not correct)
  st=r['stats'][m['side']];st['points']+=pts;st['correct' if correct else 'wrong']+=1
  save(c,k,r);return jsonify(view(k,r,'player'))
@app.post('/api/<k>/qz-live-answer')
def qz_live_answer(k):
 d=request.get_json(silent=True)
 if not isinstance(d,dict):return error('invalid')
 if throttled('answer'):return error('fast',429)
 with db(True) as c:
  r=get(c,k);m=r['members'].get(hashkey(tok(k,'player'))) if r else None
  if not m or m['status']!='accepted':return error('forbidden',403)
  ql=r.get('qzLive')
  if not ql or r['phase']=='lobby':return error('unavailable',409)
  uid=str(m['id'])
  if uid in ql['results']:return error('unavailable',409)  # جواب واحد لكل سؤال
  norm=lambda x:' '.join(str(x).split()).casefold()
  correct=bool(str(d.get('text') or '').strip()) and norm(d.get('text'))==norm(QZ_BANK[ql['idx']][1])
  pts=r['settings']['points'] if correct else 0
  ql['results'][uid]=dict(uid=m['id'],name=m['name'],side=m['side'],correct=correct,points=pts)
  m['points']+=pts;m['correct']=m.get('correct',0)+int(correct);m['wrong']=m.get('wrong',0)+int(not correct)
  st=r['stats'][m['side']];st['points']+=pts;st['correct' if correct else 'wrong']+=1
  save(c,k,r);return jsonify(view(k,r,'player'))
def gc_loop():
 import threading as _t
 def sweep():
  time.sleep(600)
  try:room_gc()
  except Exception as e:app.logger.warning('room-gc failed: %s',e)
  sweep()
 _t.Thread(target=sweep,daemon=True).start()
gc_loop()
if __name__=='__main__':app.run(host='0.0.0.0',port=int(os.getenv('PORT','8000')),threaded=True)
