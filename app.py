import os, secrets, json, datetime
from flask import Flask, request, session, redirect, render_template_string, abort
import requests
app=Flask(__name__); app.secret_key=os.environ.get('SESSION_SECRET') or secrets.token_hex(32)
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax', SESSION_COOKIE_SECURE=True, MAX_CONTENT_LENGTH=100*1024*1024)
BASE='https://www.googleapis.com/youtube/v3/'
def token():
 t=session.get('token');
 if not t: raise ValueError('Connect YouTube first')
 return {'Authorization':'Bearer '+t}
def get(url,params):
 r=requests.get(url,params=params,headers=token(),timeout=30);r.raise_for_status();return r.json()
def env(k):
 v=os.getenv(k)
 if not v: raise ValueError('Missing server setting: '+k)
 return v
@app.get('/connect')
def connect():
 from urllib.parse import urlencode
 state=secrets.token_urlsafe(32);session['state']=state
 return redirect('https://accounts.google.com/o/oauth2/v2/auth?'+urlencode(dict(client_id=env('GOOGLE_CLIENT_ID'),redirect_uri=env('PUBLIC_URL').rstrip('/')+'/callback',response_type='code',scope='https://www.googleapis.com/auth/youtube.readonly https://www.googleapis.com/auth/yt-analytics.readonly https://www.googleapis.com/auth/youtube.upload',state=state,prompt='consent')))
@app.get('/callback')
def callback():
 if not session.get('state') or request.args.get('state')!=session.pop('state'):abort(400)
 r=requests.post('https://oauth2.googleapis.com/token',data=dict(code=request.args['code'],client_id=env('GOOGLE_CLIENT_ID'),client_secret=env('GOOGLE_CLIENT_SECRET'),redirect_uri=env('PUBLIC_URL').rstrip('/')+'/callback',grant_type='authorization_code'),timeout=30);r.raise_for_status();session['token']=r.json()['access_token'];return redirect('/')
@app.route('/',methods=['GET','POST'])
def home():
 result=''; video=None
 if 'csrf' not in session:session['csrf']=secrets.token_urlsafe(24)
 if request.method=='POST':
  if request.form.get('csrf')!=session['csrf']:abort(400)
  try:
   action=request.form['action']; prompt=request.form.get('prompt','')
   if action=='analytics':
    ch=get(BASE+'channels',dict(part='snippet,statistics',mine='true')); today=datetime.date.today(); a=get('https://youtubeanalytics.googleapis.com/v2/reports',dict(ids='channel==MINE',startDate=str(today-datetime.timedelta(days=28)),endDate=str(today),metrics='views,estimatedMinutesWatched,subscribersGained,subscribersLost'));result=json.dumps({'channel':ch,'last28days':a},indent=2)
   elif action=='script':
    r=requests.post('https://generativelanguage.googleapis.com/v1beta/models/'+env('GEMINI_MODEL')+':generateContent',headers={'x-goog-api-key':env('GEMINI_KEY')},json={'contents':[{'parts':[{'text':'Create a YouTube video script, scene prompts, narration, subtitles, title, description and hashtags for: '+prompt}]}]},timeout=60);r.raise_for_status();result=r.json()['candidates'][0]['content']['parts'][0]['text']
   elif action=='video':
    if request.form.get('approve')!='yes':raise ValueError('Confirm provider charge first')
    r=requests.post('https://queue.fal.run/'+env('FAL_MODEL'),headers={'Authorization':'Key '+env('FAL_KEY')},json={'prompt':prompt},timeout=30);r.raise_for_status(); data=r.json(); session['job']=data['response_url'];session['status']=data['status_url'];result='Video submitted. Check status later.'
   elif action=='status':
    h={'Authorization':'Key '+env('FAL_KEY')};u=session['status'];r=requests.get(u,headers=h,timeout=30);r.raise_for_status();result=r.json().get('status','Unknown');
    if result=='COMPLETED':
     r=requests.get(session['job'],headers=h,timeout=30);r.raise_for_status();video=r.json().get('video',{}).get('url');result='Video ready' if video else json.dumps(r.json())
   elif action=='upload':
    if request.form.get('approve')!='yes':raise ValueError('Approve upload first')
    f=request.files['file']; meta={'snippet':{'title':request.form['title'],'description':prompt},'status':{'privacyStatus':'private'}}
    r=requests.post('https://www.googleapis.com/upload/youtube/v3/videos',params={'uploadType':'resumable','part':'snippet,status'},headers={**token(),'X-Upload-Content-Type':f.mimetype},json=meta,timeout=30);r.raise_for_status();r=requests.put(r.headers['Location'],data=f.read(),headers={'Content-Type':f.mimetype},timeout=180);r.raise_for_status();result='Private upload: '+r.json()['id']
   elif action=='logout':session.clear();return redirect('/')
  except Exception as e:result='Action failed: '+str(e).split('?')[0][:400]
 return render_template_string(PAGE,result=result,video=video,csrf=session['csrf'],connected=bool(session.get('token')))
PAGE='''<!doctype html><html><head><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="apple-mobile-web-app-capable" content="yes"><title>My AI YouTube Studio</title><style>body{font:16px system-ui;background:#111827;color:#fff;max-width:700px;margin:auto;padding:20px}section{background:#202b3d;padding:18px;border-radius:16px;margin:16px 0}button,a{background:#e53945;color:white;padding:12px;border:0;border-radius:9px;display:inline-block;text-decoration:none;margin:6px 0;font-size:16px}textarea,input:not([type=checkbox]){box-sizing:border-box;width:100%;padding:12px;margin:8px 0;font-size:16px}pre{white-space:pre-wrap;overflow-wrap:anywhere}video{width:100%}</style></head><body><h1>My AI YouTube Studio</h1><p>Budget target: AUD $10/month • provider limits must be configured separately</p><section><h2>YouTube</h2><p>{{'Session connected' if connected else 'Not connected'}}</p><a href="/connect">Connect Google account</a><form method="post"><input type="hidden" name="csrf" value="{{csrf}}"><button name="action" value="analytics">Load analytics</button> <button name="action" value="logout">Disconnect session</button></form></section><section><h2>AI creation</h2><form method="post"><input type="hidden" name="csrf" value="{{csrf}}"><textarea name="prompt" required placeholder="Video idea or scene prompt"></textarea><button name="action" value="script">Script + SEO</button><p><label><input type="checkbox" name="approve" value="yes"> I checked the provider price and approve this paid generation</label></p><button name="action" value="video">Generate AI clip</button></form><form method="post"><input type="hidden" name="csrf" value="{{csrf}}"><button name="action" value="status">Check clip status</button></form></section><section><h2>Private upload</h2><form method="post" enctype="multipart/form-data"><input type="hidden" name="csrf" value="{{csrf}}"><input name="title" required placeholder="Title"><textarea name="prompt" placeholder="Description"></textarea><input type="file" name="file" accept="video/*" required><label><input type="checkbox" name="approve" value="yes" required> Approve private upload</label><button name="action" value="upload">Upload</button></form></section>{% if result %}<section><h2>Result</h2><pre>{{result}}</pre>{% if video %}<video controls src="{{video}}"></video><a href="{{video}}">Open clip</a>{% endif %}</section>{% endif %}</body></html>'''
if __name__=='__main__':app.run(port=8080)
