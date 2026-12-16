"""ELC+ TCP/JSON test client. Run with Python 3; only standard library required."""
import json
import queue
import socket
import threading
import time
import tkinter as tk
from tkinter import ttk, scrolledtext

BG = "#0f1927"
PANEL = "#1c2b3e"
FIELD = "#263a51"
BLUE = "#326da4"
TEXT = "#edf3fa"
MUTED = "#a9bfd8"
GREEN = "#23764f"
RED = "#a3363d"
AMBER = "#a97827"

LEASE_SECONDS = 10
RENEW_SECONDS = 3
POLL_SECONDS = 2


class Session:
    """One connection and one network thread; never calls Tk."""
    def __init__(self, host, port, token):
        self.host, self.port, self.token = host, port, token
        self.events = queue.Queue()
        self.commands = queue.Queue(maxsize=64)
        self.stopping = threading.Event()
        self.sock = None
        self.thread = threading.Thread(target=self._run, daemon=True, name="ELC-Test-Client")

    def start(self):
        self.thread.start()

    def send(self, action, **fields):
        if self.stopping.is_set():
            return False
        try:
            self.commands.put_nowait((action, fields))
            return True
        except queue.Full:
            return False

    def close(self):
        self.stopping.set()
        sock = self.sock
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def _request(self, reader, action, fields):
        msg = dict(fields, action=action, token=self.token)
        self.sock.sendall((json.dumps(msg, ensure_ascii=False, allow_nan=False)+"\n").encode("utf-8"))
        line = reader.readline(1024*1024+1)
        if not line or len(line)>1024*1024 or not line.endswith(b"\n"):
            raise ConnectionError("Ufullstendig svar fra ELC+")
        result = json.loads(line.decode("utf-8"))
        if not isinstance(result, dict) or type(result.get("success")) is not bool:
            raise ValueError("Ugyldig API-svar")
        return result

    def _run(self):
        held = {}
        reason = "Frakoblet"
        try:
            with socket.create_connection((self.host, self.port), timeout=3) as sock:
                self.sock = sock
                sock.settimeout(8)
                if self.stopping.is_set():
                    return
                with sock.makefile("rb") as reader:
                    buttons = self._request(reader, "get_buttons", {})
                    self.events.put(("reply", "get_buttons", {}, buttons))
                    if not buttons["success"]:
                        raise ConnectionError(buttons.get("error", "API-tilkobling avvist"))
                    status = self._request(reader, "get_status", {})
                    if not status["success"]:
                        raise ConnectionError(status.get("error", "Kunne ikke hente status"))
                    self.events.put(("connected",))
                    self.events.put(("status", status))
                    next_poll = time.monotonic()+POLL_SECONDS
                    while not self.stopping.is_set():
                        # Commands are serialised on the same connection. The
                        # Flash owner is this TCP connection, not its IP alone.
                        try:
                            action, fields = self.commands.get(timeout=.1)
                        except queue.Empty:
                            action = None
                        if self.stopping.is_set():
                            break
                        if action is not None:
                            # A release is removed from renewal immediately.
                            if action=="flash_off":
                                held.pop(fields["name"], None)
                            result = self._request(reader, action, fields)
                            self.events.put(("reply", action, fields, result))
                            if action=="flash_on" and result["success"]:
                                held[fields["name"]] = time.monotonic()+RENEW_SECONDS
                            if action=="flash_off" and not result["success"]:
                                # Closing the connection is safer than leaving
                                # a rejected release outstanding.
                                raise ConnectionError(result.get("error", "Flash kunne ikke frigis"))
                            if action=="get_status" and result["success"]:
                                next_poll=time.monotonic()+POLL_SECONDS
                            elif action in ("start_sequence","stop_sequence","flash_on","flash_off"):
                                next_poll=min(next_poll,time.monotonic()+.25)
                        now = time.monotonic()
                        # Prioritise queued button releases over automatic refresh.
                        if not self.commands.empty():
                            continue
                        for name, deadline in list(held.items()):
                            if self.stopping.is_set() or not self.commands.empty():
                                break
                            if now>=deadline:
                                result=self._request(reader,"flash_on",dict(name=name,hold_seconds=LEASE_SECONDS))
                                if not result["success"]:
                                    raise ConnectionError(result.get("error","Flash-fornyelse ble avvist"))
                                held[name]=time.monotonic()+RENEW_SECONDS
                        if time.monotonic()>=next_poll and self.commands.empty() and not self.stopping.is_set():
                            result=self._request(reader,"get_status",{})
                            if not result["success"]:
                                raise ConnectionError(result.get("error","Status ble avvist"))
                            self.events.put(("status",result))
                            next_poll=time.monotonic()+POLL_SECONDS
        except (OSError, ValueError, KeyError) as e:
            if not self.stopping.is_set():
                reason=f"Forbindelsen avsluttet: {e}"
        finally:
            self.stopping.set()
            self.sock=None
            self.events.put(("disconnected", reason))


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("ELC+ · API-test")
        self.geometry("950x700")
        self.minsize(710, 540)
        self.configure(bg=BG)
        self.session=None
        self.connected=False
        self.buttons=[]
        self.flash_widgets={}
        self.held=set()
        self.confirmed=set()
        self.status_data={}
        self.log_lines=0
        self.protocol("WM_DELETE_WINDOW",self.on_close)
        self._setup_styles()
        self._build()
        self.bind_all("<ButtonRelease-1>", self.release_held, add="+")
        self.bind("<FocusOut>",self.check_focus,add="+")
        self.bind("<Escape>",self.release_held,add="+")
        self.after(60,self.poll_events)

    def _setup_styles(self):
        st=ttk.Style(self)
        st.theme_use("clam")
        st.configure(".",background=BG,foreground=TEXT,font=("Segoe UI",10))
        st.configure("TFrame",background=BG)
        st.configure("Panel.TFrame",background=PANEL)
        st.configure("TLabel",background=BG,foreground=TEXT)
        st.configure("Panel.TLabel",background=PANEL,foreground=TEXT)
        st.configure("Muted.TLabel",background=BG,foreground=MUTED)
        st.configure("PanelMuted.TLabel",background=PANEL,foreground=MUTED)
        st.configure("Heading.TLabel",font=("Segoe UI",13,"bold"),background=BG,foreground=TEXT)
        st.configure("TEntry",fieldbackground=FIELD,foreground=TEXT,insertcolor=TEXT,padding=5)
        st.configure("TButton",background=FIELD,foreground=TEXT,padding=(10,7),borderwidth=0)
        st.map("TButton",background=[("disabled",PANEL),("active",BLUE)],foreground=[("disabled","#7c90a8")])
        st.configure("Accent.TButton",background=BLUE,foreground=TEXT,padding=(12,8))
        st.map("Accent.TButton",background=[("disabled",PANEL),("active","#4184bd")])
        st.configure("Danger.TButton",background=RED,foreground=TEXT)
        st.map("Danger.TButton",background=[("disabled",PANEL),("active","#be454c")])
        st.configure("Panel.TCheckbutton",background=PANEL,foreground=MUTED)
        st.map("Panel.TCheckbutton",background=[("active",PANEL)])
        st.configure("Vertical.TScrollbar",background=FIELD,troughcolor=PANEL,bordercolor=PANEL,arrowcolor=TEXT)

    def _build(self):
        header=ttk.Frame(self,padding=(18,14,18,5))
        header.pack(fill="x")
        ttk.Label(header,text="ELC+ API-test",font=("Segoe UI",23,"bold")).pack(side="left")
        self.connection_status=tk.Label(header,text="● Frakoblet",bg=BG,fg=MUTED,font=("Segoe UI",11,"bold"))
        self.connection_status.pack(side="right")
        conn=ttk.Frame(self,style="Panel.TFrame",padding=12)
        conn.pack(fill="x",padx=18,pady=(8,12))
        self.host=tk.StringVar(value="127.0.0.1")
        self.port=tk.StringVar(value="8765")
        self.token=tk.StringVar()
        self.host_entry=self._entry(conn,0,"IP-adresse / vertsnavn",self.host,24)
        self.port_entry=self._entry(conn,1,"TCP-port",self.port,9)
        self.token_entry=self._entry(conn,2,"API-nøkkel",self.token,30,show="*")
        conn.columnconfigure(0,weight=1); conn.columnconfigure(2,weight=2)
        self.reveal=tk.BooleanVar(value=False)
        ttk.Checkbutton(conn,style="Panel.TCheckbutton",text="Vis",variable=self.reveal,
                        command=lambda:self.token_entry.configure(show="" if self.reveal.get() else "*")).grid(row=1,column=3,padx=(0,6),sticky="w")
        self.connect_button=ttk.Button(conn,text="Koble til",style="Accent.TButton",command=self.connect)
        self.connect_button.grid(row=1,column=4,padx=(4,0))
        self.disconnect_button=ttk.Button(conn,text="Koble fra",command=self.disconnect,state="disabled")
        self.disconnect_button.grid(row=1,column=5,padx=(6,0))
        # Connection controls remain fixed while the button list scrolls.
        bar=ttk.Frame(self,padding=(18,0,18,6)); bar.pack(fill="x")
        self.refresh_button=ttk.Button(bar,text="Hent knapper",command=self.refresh,state="disabled")
        self.refresh_button.pack(side="left")
        self.status_button=ttk.Button(bar,text="Hent status",command=lambda:self.send("get_status"),state="disabled")
        self.status_button.pack(side="left",padx=6)
        self.stop_button=ttk.Button(bar,text="Stopp API-sekvenser",style="Danger.TButton",
                                   command=lambda:self.send("stop_sequence"),state="disabled")
        self.stop_button.pack(side="right")
        center=ttk.Frame(self,padding=(18,0,18,12))
        center.pack(fill="both",expand=True)
        center.columnconfigure(0,weight=3,minsize=310)
        center.columnconfigure(1,weight=2,minsize=265)
        center.rowconfigure(1,weight=1)
        ttk.Label(center,text="Styring",style="Heading.TLabel").grid(row=0,column=0,sticky="w",pady=(0,8))
        ttk.Label(center,text="Systemstatus og logg",style="Heading.TLabel").grid(row=0,column=1,sticky="w",padx=(14,0),pady=(0,8))
        left=ttk.Frame(center,style="Panel.TFrame")
        left.grid(row=1,column=0,sticky="nsew")
        self.canvas=tk.Canvas(left,bg=PANEL,highlightthickness=0)
        self.canvas.pack(side="left",fill="both",expand=True)
        sb=ttk.Scrollbar(left,orient="vertical",command=self.canvas.yview)
        sb.pack(side="right",fill="y")
        self.canvas.configure(yscrollcommand=sb.set)
        self.card_area=ttk.Frame(self.canvas,style="Panel.TFrame",padding=12)
        self.canvas_window=self.canvas.create_window((0,0),window=self.card_area,anchor="nw")
        self.card_area.bind("<Configure>",lambda _:self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>",lambda e:self.canvas.itemconfigure(self.canvas_window,width=e.width))
        self.canvas.bind_all("<MouseWheel>",self._wheel,add="+")
        right=ttk.Frame(center,style="Panel.TFrame",padding=10)
        right.grid(row=1,column=1,sticky="nsew",padx=(14,0))
        self.takeover=tk.Label(right,text="Takeover: –",bg=FIELD,fg=MUTED,font=("Segoe UI",11,"bold"),padx=10,pady=8,anchor="w")
        self.takeover.pack(fill="x")
        self.summary=tk.Label(right,text="Koble til ELC+ for å hente status.",bg=PANEL,fg=TEXT,
                              anchor="nw",justify="left",wraplength=260,pady=10)
        self.summary.pack(fill="x")
        right.bind("<Configure>",lambda e:self.summary.configure(wraplength=max(180,e.width-22)))
        toolbar=ttk.Frame(right,style="Panel.TFrame"); toolbar.pack(fill="x",pady=(4,5))
        ttk.Label(toolbar,text="API-logg",style="Panel.TLabel",font=("Segoe UI",10,"bold")).pack(side="left")
        ttk.Button(toolbar,text="Tøm",command=self.clear_log).pack(side="right")
        self.log=scrolledtext.ScrolledText(right,bg=BG,fg=TEXT,insertbackground=TEXT,relief="flat",wrap="word",
                                          font=("Consolas",9),height=10,state="disabled",padx=8,pady=8)
        self.log.pack(fill="both",expand=True)
        self.log.tag_configure("error",foreground="#ff9b9e")
        self.log.tag_configure("ok",foreground="#a2e2b9")
        self.draw_buttons()

    def _entry(self,frame,col,label,var,width,**kw):
        ttk.Label(frame,text=label,style="PanelMuted.TLabel").grid(row=0,column=col,sticky="w",padx=(0,8))
        entry=ttk.Entry(frame,textvariable=var,width=width,**kw)
        entry.grid(row=1,column=col,sticky="ew",padx=(0,8),pady=(4,0))
        return entry

    def _wheel(self,event):
        # Only the card list should scroll when the pointer is inside it.
        widget=self.winfo_containing(event.x_root,event.y_root)
        while widget is not None:
            if widget is self.canvas or widget is self.card_area:
                self.canvas.yview_scroll(-int(event.delta/120),"units")
                return "break"
            widget=getattr(widget,"master",None)

    def log_message(self,text,error=False):
        self.log.configure(state="normal")
        stamp=time.strftime("%H:%M:%S")
        self.log.insert("end",f"{stamp}  {text}\n", "error" if error else "ok")
        self.log_lines+=1
        if self.log_lines>300:
            self.log.delete("1.0","25.0")
            self.log_lines-=24
        self.log.see("end"); self.log.configure(state="disabled")

    def clear_log(self):
        self.log.configure(state="normal"); self.log.delete("1.0","end"); self.log.configure(state="disabled"); self.log_lines=0

    def set_connection(self,state,text):
        self.connected=state=="connected"
        busy=state in ("connecting","connected","disconnecting")
        self.connection_status.configure(text=text,fg="#87dfaa" if self.connected else "#edc278" if busy else MUTED)
        self.connect_button.configure(state="disabled" if busy else "normal")
        self.disconnect_button.configure(state="normal" if state in ("connecting","connected") else "disabled")
        for widget in (self.host_entry,self.port_entry,self.token_entry):
            widget.configure(state="disabled" if busy else "normal")
        for widget in (self.refresh_button,self.status_button,self.stop_button):
            widget.configure(state="normal" if self.connected else "disabled")

    def connect(self):
        if self.session is not None:
            return
        try:
            host=self.host.get().strip()
            port=int(self.port.get())
            token=self.token.get().strip()
            if not host or not 1<=port<=65535 or not token:
                raise ValueError("Oppgi IP-adresse, port og API-nøkkel.")
        except ValueError as e:
            self.log_message(str(e),True)
            return
        self.buttons=[]; self.status_data={}; self.held.clear(); self.confirmed.clear()
        self.set_connection("connecting","● Kobler til …")
        self.draw_buttons()
        self.log_message(f"Kobler til {host}:{port}")
        self.session=Session(host,port,token)
        self.session.start()

    def disconnect(self):
        if self.session is None:
            return
        # The server releases all flashes belonging to this connection.
        self.held.clear(); self.confirmed.clear()
        self.set_connection("disconnecting","● Kobler fra …")
        self.session.close()
        self.draw_buttons()

    def on_close(self):
        if self.session is not None:
            self.session.close()
        self.destroy()

    def send(self,action,**fields):
        if not self.connected or self.session is None:
            return False
        if not self.session.send(action,**fields):
            self.log_message("Kommando kunne ikke legges i kø. Forbindelsen lukkes.",True)
            self.disconnect()
            return False
        return True

    def refresh(self):
        self.release_held()
        self.send("get_buttons")

    def draw_buttons(self):
        for child in self.card_area.winfo_children(): child.destroy()
        self.flash_widgets={}
        if not self.connected:
            ttk.Label(self.card_area,text="Koble til for å hente API-knapper.",style="PanelMuted.TLabel",wraplength=270).pack(anchor="w",pady=8)
            return
        for kind,title in (("sequence","Sekvenser"),("flash","Flash – hold inne")):
            group=ttk.Frame(self.card_area,style="Panel.TFrame")
            group.pack(fill="x",pady=(0,12))
            ttk.Label(group,text=title,style="Panel.TLabel",font=("Segoe UI",13,"bold")).pack(anchor="w",pady=(0,6))
            items=[b for b in self.buttons if b.get("type")==kind]
            if not items:
                ttk.Label(group,text="Ingen API-aktiverte knapper",style="PanelMuted.TLabel").pack(anchor="w",pady=5)
            for item in items:
                name=item["name"]; label=item.get("label",name)
                if kind=="sequence":
                    row=ttk.Frame(group,style="Panel.TFrame"); row.pack(fill="x",pady=3)
                    info=ttk.Frame(row,style="Panel.TFrame"); info.pack(side="left",fill="x",expand=True)
                    ttk.Label(info,text=label,style="Panel.TLabel",font=("Segoe UI",11,"bold"),wraplength=220).pack(anchor="w")
                    detail=name+(" · Takeover" if item.get("takeover") else "")+(" · Loop" if item.get("loop") else "")
                    ttk.Label(info,text=detail,style="PanelMuted.TLabel",wraplength=220).pack(anchor="w")
                    ttk.Button(row,text="Stopp",command=lambda n=name:self.send("stop_sequence",name=n)).pack(side="right",padx=(4,0))
                    ttk.Button(row,text="Start",style="Accent.TButton",command=lambda n=name:self.send("start_sequence",name=n)).pack(side="right",padx=(6,0))
                else:
                    row=ttk.Frame(group,style="Panel.TFrame"); row.pack(fill="x",pady=4)
                    widget=tk.Button(row,text=label+"  ·  HOLD",font=("Segoe UI",11,"bold"),
                                     bg=BLUE,fg=TEXT,activebackground=GREEN,activeforeground=TEXT,
                                     relief="flat",borderwidth=0,pady=10,cursor="hand2",wraplength=280)
                    widget.pack(fill="x")
                    widget.bind("<ButtonPress-1>",lambda event,n=name:self.press_flash(n))
                    widget.bind("<ButtonRelease-1>",self.release_held)
                    self.flash_widgets[name]=(widget,label)
                    ttk.Label(row,text=f"{name} · Takeover {item.get('takeover',0)}",style="PanelMuted.TLabel").pack(anchor="w",padx=3)
        self.update_flash_buttons()

    def press_flash(self,name):
        if name not in self.held and self.connected:
            if self.send("flash_on",name=name,hold_seconds=LEASE_SECONDS):
                self.held.add(name)
                self.update_flash_buttons()
        return "break"

    def release_held(self,event=None):
        for name in list(self.held):
            self.send("flash_off",name=name)
        self.held.clear()
        self.update_flash_buttons()
        # No "break" here: leave normal button releases unaffected.

    def check_focus(self,event=None):
        self.after_idle(lambda:self.release_held() if self.focus_displayof() is None else None)

    def update_flash_buttons(self):
        takeover=bool(self.status_data.get("takeover"))
        for name,(button,label) in self.flash_widgets.items():
            if name in self.confirmed and name in self.held:
                suffix="BLOKKERT AV TAKEOVER" if takeover else "AKTIV"
                color=AMBER if takeover else GREEN
            elif name in self.held: suffix="VENTER"; color=AMBER
            elif name in self.confirmed: suffix="FRIGIR …"; color=AMBER
            else: suffix="HOLD"; color=BLUE
            button.configure(text=label+"  ·  "+suffix,bg=color,activebackground=color)

    def set_status(self,status):
        self.status_data=status
        takeover=bool(status.get("takeover"))
        self.takeover.configure(text="TAKEOVER AKTIV" if takeover else "Takeover: av",
                                bg=RED if takeover else FIELD,fg=TEXT if takeover else MUTED)
        lines=[]
        for seq in status.get("sequences",[]):
            name=seq.get("name","Ukjent")
            origin="API" if seq.get("run_id") else "lokal"
            lines.append(f"{name} · trinn {seq.get('step','?')} ({origin})")
        if not lines: lines.append("Ingen aktive sekvenser")
        flashes=status.get("flashes",[])
        if flashes:
            names=sorted({str(f.get("name") or "?") for f in flashes})
            lines.append("API-Flash: "+", ".join(names))
        else: lines.append("Ingen aktive API-Flash")
        if status.get("status"): lines.append(str(status["status"]))
        self.summary.configure(text="\n".join(lines))
        self.update_flash_buttons()

    def accept_reply(self,action,fields,result):
        success=result.get("success") is True
        # The key never enters the visible log; responses are safe summaries of
        # API fields, and periodic status polls do not spam the log.
        args=json.dumps(fields,ensure_ascii=False) if fields else ""
        self.log_message(f"→ {action} {args}".rstrip())
        self.log_message("← "+json.dumps(result,ensure_ascii=False),not success)
        if action=="get_buttons" and success:
            self.buttons=[b for b in result.get("buttons",[]) if isinstance(b,dict) and
                          isinstance(b.get("name"),str) and b.get("type") in ("flash","sequence")]
            if self.connected: self.draw_buttons()
        elif action=="get_status" and success:
            self.set_status(result)
        elif action=="flash_on":
            name=fields["name"]
            if success:
                self.confirmed.add(name)
                self.status_data["takeover"]=not result.get("output_active",True)
            else:
                self.held.discard(name); self.confirmed.discard(name)
            self.update_flash_buttons()
        elif action=="flash_off":
            self.confirmed.discard(fields["name"])
            self.update_flash_buttons()

    def poll_events(self):
        session=self.session
        if session is not None:
            for _ in range(80):
                try: event=session.events.get_nowait()
                except queue.Empty: break
                typ=event[0]
                if typ=="reply":
                    self.accept_reply(*event[1:])
                elif typ=="connected" and not session.stopping.is_set():
                    self.set_connection("connected","● Tilkoblet")
                    self.draw_buttons()
                    self.log_message("API-nøkkel godkjent.")
                elif typ=="status":
                    if self.connected: self.set_status(event[1])
                elif typ=="disconnected":
                    self.session=None
                    self.held.clear(); self.confirmed.clear(); self.buttons=[]; self.status_data={}
                    self.set_connection("disconnected","● Frakoblet")
                    self.takeover.configure(text="Takeover: –",bg=FIELD,fg=MUTED)
                    self.summary.configure(text="Koble til ELC+ for å hente status.")
                    self.draw_buttons()
                    self.log_message(event[1],event[1]!="Frakoblet")
                    break
        self.after(60,self.poll_events)


if __name__=="__main__":
    App().mainloop()
