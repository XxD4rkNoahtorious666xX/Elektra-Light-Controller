"""Status strip counts with real loopback TCP/HTTP in offline Qt simulation."""
import os,sys,tempfile,time,socket,threading,json,http.cookiejar,urllib.request,urllib.error
from pathlib import Path
os.environ['QT_QPA_PLATFORM']='offscreen'
os.environ['ELC_SIMULATE']='1'
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

with tempfile.TemporaryDirectory() as directory:
    os.environ['ELC_DATA_DIR']=directory
    from PySide6.QtWidgets import QApplication
    from PySide6.QtGui import QFont,QFontMetrics
    from ui import widgets as q
    from ui.main_window import MainWindow
    from ui.connections import connection_status
    from web_server import SESSION_IDLE,WEB_ACTIVE_WINDOW
    from api_server import MAX_CLIENTS

    app=QApplication([]);q.apply_theme(app)
    w=MainWindow();w.show();w.resize(1200,800)
    errors=[]
    sys.excepthook=lambda t,e,tb:(errors.append(e),sys.__excepthook__(t,e,tb))
    def spin(ms=150):
        end=time.monotonic()+ms/1000
        while time.monotonic()<end:
            app.processEvents();time.sleep(.003)
        assert not errors,errors
    def wait_for(predicate,timeout=4):
        end=time.monotonic()+timeout
        while not predicate() and time.monotonic()<end:spin(40)
        assert predicate()
    def free_port():
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0));return sock.getsockname()[1]
    def chip(key):return w.status_strip.chips[key]
    def call(fn):
        result=[]
        def run():
            try:result.append(fn())
            except BaseException as e:result.append(e)
        t=threading.Thread(target=run,daemon=True);t.start()
        wait_for(lambda:not t.is_alive(),8)
        if isinstance(result[0],BaseException):raise result[0]
        return result[0]
    spin(900)
    assert chip('api').value=='API · Av' and chip('web').value=='Web · Av'
    assert chip('rate').value.endswith('Hz')
    w.api_config=dict(enabled=True,host='127.0.0.1',port=free_port(),token='testkey'*6)
    w.web_config=dict(enabled=True,host='127.0.0.1',port=free_port(),code='testweb1234')
    w.start_api_server();w.start_web_server()
    wait_for(lambda:chip('api').value==f'API · 0/{MAX_CLIENTS}' and chip('web').value=='Web · 0')
    clients=[socket.create_connection(('127.0.0.1',w.api_config['port'])) for _ in range(2)]
    wait_for(lambda:chip('api').value==f'API · 2/{MAX_CLIENTS}')
    clients[0].close()
    wait_for(lambda:chip('api').value==f'API · 1/{MAX_CLIENTS}')
    clients[1].close()
    wait_for(lambda:chip('api').value==f'API · 0/{MAX_CLIENTS}')

    url=f"http://127.0.0.1:{w.web_config['port']}"
    def browser():return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    def post(opener,path,payload):
        req=urllib.request.Request(url+path,json.dumps(payload).encode(),headers={'Content-Type':'application/json','X-ELC-Web':'1'})
        with opener.open(req,timeout=5) as r:return json.load(r)
    anonymous=browser()
    with anonymous.open(url,timeout=3) as response: assert b'id="login"' in response.read()
    assert w.web_server.session_counts()==(0,0)
    try: post(anonymous,'/login',dict(code='wrong'))
    except urllib.error.HTTPError as e: assert e.code==401
    else: raise AssertionError('Wrong code accepted')
    assert w.web_server.session_counts()==(0,0)
    first,second=browser(),browser()
    for opener in (first,second):
        assert post(opener,'/login',dict(code=w.web_config['code']))['success']
    wait_for(lambda:chip('web').value=='Web · 2')
    assert w.web_server.session_counts()==(2,2)
    # Requests from multiple tabs sharing the same login count as one browser.
    for tab in ('a'*32,'b'*32):
        assert call(lambda tab=tab:post(first,'/command',dict(action='get_buttons',tab=tab)))['success']
    assert w.web_server.session_counts()==(2,2)
    # Simulate the first browser being closed/hidden long enough to miss polls.
    # Its cookie stays valid but it no longer counts as active.
    server=w.web_server
    with server.lock:
        key=next(iter(server.sessions))
        server.sessions[key]=time.monotonic()+SESSION_IDLE-WEB_ACTIVE_WINDOW-1
    wait_for(lambda:chip('web').value=='Web · 1')
    assert server.session_counts()==(2,1)
    rows={r['key']:r for r in connection_status(w)}
    assert rows['web']['active_count']==1 and rows['web']['valid_count']==2
    assert '2 / 16 gyldige innlogginger' in chip('web').detail and '1 aktiv webøkt' in chip('web').detail
    # Reactivating a browser immediately reuses its valid login.
    assert call(lambda:post(first,'/command',dict(action='get_buttons',tab='a'*32)))['success']
    wait_for(lambda:chip('web').value=='Web · 2')
    # Narrow window still has space for all new labels.
    w.resize(850,600);spin(200)
    font=QFont('Segoe UI');font.setPixelSize(11)
    for key in ('api','web'):
        assert QFontMetrics(font).horizontalAdvance(chip(key).value)<=chip(key).width()-20
    # Both services disabled/faulted should show status, not stale counts.
    w.stop_api_server();w.stop_web_server()
    assert server.session_counts()==(0,0)
    w.api_config['enabled']=False;w.web_config['enabled']=False
    wait_for(lambda:chip('api').value=='API · Av' and chip('web').value=='Web · Av')
    w.api_error='Port opptatt';w.web_error='Port opptatt'
    wait_for(lambda:chip('api').value=='API · Feil' and chip('web').value=='Web · Feil')
    w.close_app();spin(200)
print('PASS: live API connect/disconnect, login/active web activity with expiry and multiple tabs, service stop/error, compact status, Hz.')
