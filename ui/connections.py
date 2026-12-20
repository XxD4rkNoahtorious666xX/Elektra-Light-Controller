"""Read-only connection diagnostics. No transport requests run on the GUI thread."""
import theme
from time import monotonic
from PySide6.QtCore import QTimer
from storage import SIMULATE, wled_key, format_mac
from api_server import MAX_CLIENTS
from artnet import default_artnet_config, PORT
from web_server import MAX_SESSIONS, WEB_ACTIVE_WINDOW
from ui import widgets as q
from ui.topology import ConnectionMap, topology_nodes

COLORS = dict(ok=theme.SUCCESS_TEXT, warning=theme.WARNING_TEXT, error=theme.DANGER_SOFT, inactive=theme.MUTED, simulated=theme.SIMULATION_TEXT)


def _live(server):
    return bool(server is not None and not server.stopped.is_set()
                and server.thread is not None and server.thread.is_alive())


def _endpoint(config):
    host,port=config['host'],config['port']
    return f'{host}:{port}' + (' · alle lokale nettverksgrensesnitt' if host=='0.0.0.0' else '')


def connection_status(window, now=None):
    """Collect worker snapshots only; never connect, ping, or send lighting data."""
    now=monotonic() if now is None else now
    def row(key,title,endpoint,status,level,detail):
        return dict(key=key,title=title,endpoint=endpoint,status=status,level=level,detail=detail)

    output=window.dmx_output
    info=output.get_diagnostics() if hasattr(output,'get_diagnostics') else dict(status=output.get_status())
    status=info['status']
    last=info.get('last_transfer')
    if SIMULATE:
        badge,level='Simulering','simulated'
    elif status.startswith('uDMX tilkoblet'):
        # uDMX holds the last DMX frame itself. Unchanged frames are not
        # transmitted again, so silence is not proof of a disconnection.
        badge,level=('Tilkoblet','ok') if last is not None and now-last<=10 else ('Sist bekreftet','warning')
    elif status.startswith(('Kobler','DMX USB-feil')):
        badge,level='Kobler / prøver igjen','warning'
    else:
        badge,level='Frakoblet / feil','error'
    last_text='Ingen bekreftet USB-overføring' if last is None else f'Siste USB-overføring: {max(0,int(now-last))} s siden'
    detail=status if SIMULATE else status+'\n'+last_text
    rows=[row('dmx','uDMX · USB','Univers 1',badge,level,detail)]

    devices=window.data.get('wled_devices',[])
    for device in devices:
        key=wled_key(device)
        worker=window.wled_workers.get(key)
        info=worker.status() if worker is not None else {}
        identity=info.get('identity','pending')
        if SIMULATE:
            badge,level='Simulering','simulated'
        elif identity in ('mismatch','no_mac','unverified'):
            badge,level='Blokkert','error'
        elif identity=='verified' and info.get('online'):
            badge,level='Tilkoblet','ok'
        elif identity=='pending':
            badge,level='Kobler til','warning'
        else:
            badge,level='Frakoblet / feil','error'
        lines=[info.get('message') or 'Venter på tilkobling',
               'Forventet MAC: '+format_mac(device.get('mac'))]
        if info.get('observed_mac'):
            lines.append('Funnet MAC: '+format_mac(info['observed_mac']))
        if info.get('device_name'):
            lines.append('Enhetsnavn: '+info['device_name'])
        if identity=='verified' and info.get('online') and info.get('state') is not None:
            lines.append(f"{len(info['state'].get('seg',[]))} segmenter")
        elif identity=='offline' and info.get('error'):
            lines.append(info['error'])
        rows.append(row(key,device['name'],device['host'],badge,level,'\n'.join(lines)))

    def listener(kind,title,config,server,error,active_detail):
        counts={}
        if _live(server):
            detail,counts=active_detail(server)
            badge,level='Kjører','ok'
        elif error:
            badge,level,detail='Feil','error',error
        elif config['enabled']:
            badge,level,detail='Ikke startet','warning','Serveren kjører ikke.' + (' Automatisk oppstart er deaktivert i simulering.' if SIMULATE else '')
        else:
            badge,level,detail='Av','inactive','Deaktivert i innstillinger.'
        # Display the actual listening address while running; config can
        # otherwise represent a planned change rather than a bound socket.
        address=_endpoint(server.config if _live(server) else config)
        return dict(row(kind,title,address,badge,level,detail),**counts)
    config=getattr(window,'artnet_config',default_artnet_config())
    worker=getattr(window,'artnet_output',None)
    error=getattr(window,'artnet_error','')
    info=worker.diagnostics() if worker is not None else {}
    error=error or info.get('error','')
    last=info.get('last_send')
    if error: badge,level,detail='Feil','error',error
    elif info.get('running') and last is not None and now-last<3:
        badge,level,detail='Sender','ok',f"{info['packets']} pakker sendt · sist for {max(0,int(now-last))} s siden"
    elif config['enabled']: badge,level,detail='Venter / ikke startet','warning','Ingen nylig UDP-overføring.'
    else: badge,level,detail='Av','inactive','Deaktivert i innstillinger.'
    rows.append(row('artnet','Art-Net · UDP',f"{config['host']}:{PORT} · Port-Address {config['base']}–{config['base']+config['universes']-1}",
                    badge,level,detail+'\nUDP gir ingen bekreftelse fra mottakeren.'))
    def api_detail(server):
        count=server.client_count()
        return f'{count} / {MAX_CLIENTS} TCP-forbindelser',dict(active_count=count,capacity=MAX_CLIENTS)
    def web_detail(server):
        valid,active=server.session_counts()
        activity='1 aktiv webøkt' if active==1 else f'{active} aktive webøkter'
        detail=(f'{valid} / {MAX_SESSIONS} gyldige innlogginger (ikke antall åpne nettlesere)'
                f'\n{activity} · aktivitet siste {WEB_ACTIVE_WINDOW} s. '
                'Flere faner med samme innlogging telles én gang.')
        return detail,dict(active_count=active,valid_count=valid,capacity=MAX_SESSIONS)
    rows.append(listener('api','TCP / API',window.api_config,window.api_server,window.api_error,api_detail))
    rows.append(listener('web','Webklient · HTTP',window.web_config,window.web_server,window.web_error,web_detail))
    return rows


class ConnectionPages:
    def connections_page(self):
        if not self.require_dev(): return
        p=self.page('Tilkoblinger')
        header=q.Frame(p,fg_color='transparent'); header.pack(fill='x',padx=8,pady=(0,6))
        summary=q.Label(header,text='',font=('Arial',15,'bold'),anchor='w')
        summary.pack(side='left',fill='x',expand=True)
        q.Button(header,text='Innstillinger',height=34,command=self.settings).pack(side='right',padx=(6,0))
        cards={}
        anchors={}
        q.Label(p,text='Tilkoblingskart',font=('Arial',19,'bold'),anchor='w').pack(fill='x',padx=8,pady=(4,5))
        map_host=q.Frame(p,fg_color='transparent');map_host.pack(fill='x',padx=6,pady=(0,4))
        topology=ConnectionMap(map_host,COLORS)
        map_host.layout().addWidget(topology,0,0)
        self.connection_map=topology
        q.Label(p,text='Logiske signalveier · trykk på en enhet for detaljer. DMX og Art-Net bekrefter ikke mottak hos lysene; TCP identifiserer ikke EKS særskilt.',
                wraplength=480,justify='left',text_color=theme.MUTED).pack(anchor='w',padx=10,pady=(0,5))
        topology.selected.connect(lambda key:p.ensureWidgetVisible(anchors[key],0,15) if key in anchors else None)
        def section(title):
            q.Label(p,text=title,font=('Arial',19,'bold'),anchor='w').pack(fill='x',padx=8,pady=(12,4))
        def add_card(info):
            card=q.Frame(p,fg_color=theme.PANEL,corner_radius=10,border_width=1,border_color=theme.BORDER)
            card.pack(fill='x',padx=6,pady=4)
            top=q.Frame(card,fg_color='transparent'); top.pack(fill='x',padx=12,pady=(9,2))
            q.Label(top,text=info['title'],font=('Arial',17,'bold'),anchor='w',wraplength=245).pack(side='left',fill='x',expand=True)
            badge=q.Label(top,text='',font=('Arial',14,'bold'),anchor='e',wraplength=170)
            badge.pack(side='right',padx=(6,0))
            q.Label(card,text=info['endpoint'],text_color=theme.MUTED,anchor='w',wraplength=480).pack(fill='x',padx=12,pady=(0,2))
            detail=q.Label(card,text='',anchor='w',justify='left',wraplength=480)
            detail.pack(fill='x',padx=12,pady=(3,9))
            cards[info['key']]=(badge,detail)
            anchors[info['key']]=card
        rows=connection_status(self)
        section('DMX')
        add_card(rows[0])
        add_card(next(r for r in rows if r['key']=='artnet'))
        q.Label(p,text='DMX gir ingen returstatus fra armaturene. uDMX-status viser siste bekreftede USB-overføring, ikke om hvert lys mottar signal.',text_color=theme.MUTED,anchor='w',justify='left',wraplength=480).pack(anchor='w',padx=10,pady=(2,5))
        section('WLED')
        wled=[r for r in rows if r['key'].startswith('wled:')]
        if not wled:
            q.Label(p,text='Ingen WLED-armaturer konfigurert.',text_color=theme.MUTED,anchor='w').pack(anchor='w',padx=10,pady=8)
        for info in wled: add_card(info)
        section('Fjernstyring')
        for info in rows[-2:]: add_card(info)

        def refresh():
            if not p.winfo_exists() or self.current_page!='Tilkoblinger':
                timer.stop()
                return
            rows=connection_status(self)
            topology.set_nodes(topology_nodes(rows,self.data['fixtures'],getattr(self,'artnet_config',default_artnet_config())))
            wled=[r for r in rows if r['key'].startswith('wled:')]
            good=sum(r['level']=='ok' for r in wled)
            summary.configure(text=f'WLED: {good} av {len(wled)} tilkoblet' if not SIMULATE else f'Simulering · {len(wled)} WLED')
            for info in rows:
                if info['key'] not in cards: continue
                badge,detail=cards[info['key']]
                badge.configure(text=info['status'],text_color=COLORS[info['level']])
                detail.configure(text=info['detail'])
                detail.setToolTip(info['detail'])

        timer=QTimer(p)
        timer.timeout.connect(refresh)
        refresh()
        timer.start(1000)
