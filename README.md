# ELC+ – PySide6

En selvstendig Qt-utgave basert på main_sekvensmapper.py. Den bruker
PySide6s native Qt Widgets, ikke Tkinter eller CustomTkinter.
Prosjektformatet og eksisterende lysmotor, DMX/uDMX, WLED og eksterne
TCP-/webgrensesnitt er videreført. Qt-layoutlaget gir de eksisterende
UI-sidene native Qt-kontroller uten en full omskriving av all lyslogikken.

## Kom i gang på Windows

1. Installer vanlig 64-bit Python, for eksempel Python 3.12 eller 3.13.
2. Pakk ut ZIP-filen i en egen mappe.
3. Ta sikkerhetskopi av det gamle prosjektet.
4. Dobbeltklikk på Start_ELC_Qt.bat. Den oppretter en separat .venv
   og installerer manglende biblioteker.
5. Aktiver Dev-mode for å redigere modeller, armaturer, makroer og effekter.

Alternativ i PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

## Overfør eksisterende prosjekt

**Ikke kjør to ELC-programmer mot de samme fysiske armaturene samtidig.**
Lukk den gamle utgaven før du begynner å bruke den nye med fysisk lys.

For en kildekodeinstallasjon kopierer du følgende fra den gamle mappen
til den nye (ved siden av main.py):

- data.json: armaturmodeller, armaturer, scener, makroer, sekvenser,
  mapper, effekter og WLED-enheter.
- show_snapshot.json: lagret oppsett (valgfritt).
- api_config.json: API-nøkkel, IP og port (valgfritt).
- web_config.json: webkode, IP og port (valgfritt).
- ELC+.ico: ditt eksisterende ikon (valgfritt, ikke med i pakken).

Hvis den gamle versjonen var installert som EXE, ligger JSON-filene
normalt i %LOCALAPPDATA%\Elektra\Light Controller.

Du kan alternativt eksportere prosjektet i gammel ELC og importere
.elcproject-filen fra Innstillinger i den nye. API- og webkonfigurasjon
må da flyttes separat dersom du vil beholde nøkler og koder.
Ikke legg konfigurasjonsfilene i Git eller del dem med andre.

Den **installerte Qt-versjonen** bruker et nytt datasted:
%LOCALAPPDATA%\Elektra\Light Controller Qt. Kopier JSON-filene dit
(eller importer prosjektet) hvis du installerer med EXE. Den gamle
installasjonen og dens prosjektmappe blir ikke overskrevet.

Hvis du har en egen tilpasset web_server.py med ikon, utseende eller
andre lokale endringer, kan du bruke den i den nye mappen forutsatt
at den støtter samme WebControlServer-grensesnitt.

## Simulering

Dobbeltklikk på Start_simulering.bat eller kjør main.py --simulate.
Ingen USB- eller WLED-utgang mot fysiske armaturer. API og web starter
ikke automatisk; i simulering kan de bare bindes til 127.0.0.1.
Simulering bruker en egen mappe simulering/ (installert: Light Controller Qt Test).
Kopier eventuelt data.json fra det gamle prosjektet inn i simulering/
før oppstart for å prøve ditt eget oppsett uten fysisk lys.

`--data-dir` kan brukes til å velge en annen datamappe.

## Filer

- main.py – oppstart, programargumenter og QApplication.
- core.py – modellvalidering, effektkurver, prosjekt- og API-hjelpere.
- storage.py – prosjektformat, datamapper og JSON-lagring.
- engine.py – lysmotor, kanalverdier, avspilling, takeover, makroer,
  WLED, og behandling av API/web-kommandoer. Motoren beholder kobling
  til UI-metoder; en helt uavhengig/headless motor er ikke ferdig skilt ut.
- ui/main_window.py – hovedvindu og navigasjon.
- ui/control.py, scenes.py, effects.py, macros.py, fixtures.py,
  monitor.py, settings.py – separate sider.
- ui/widgets.py – Qt-widgets og layout-/signalhjelpere.
- dmx_output.py – uDMX-arbeidertråd.
- wled_output.py – WLED-arbeidertråder, MAC-verifisering.
- api_server.py, web_server.py, elc_client.py – TCP, web og EKS-klient.
- simulation.py – trygg dummy-utgang for testing.
- tests/smoke_qt.py – Qt-test med eksempeldata og lokale API/web-kall.

## Bygg installer

Kopier ditt ikon ELC+.ico til prosjektmappen hvis det skal brukes.
Installer Inno Setup 6 eller 7 på Windows og kjør build_installer.bat.
PyInstaller bygger først en onedir-utgave. Inno Setup samler den i et
installasjonsprogram i Output/. Datafiler inkluderes ikke, slik at din
egen konfigurasjon bevares ved senere oppdatering. Versjonsnummer 0.1.0
er for denne separate Qt-porten.

## Teststatus

Kjør `.\.venv\Scripts\python.exe tests\smoke_qt.py` etter installasjon av
kravene. Testen kjører native Qt med midlertidige eksempeldata, simulert
DMX/WLED, lokal TCP, web og QR-kode. Den krever ingen adapter eller ESP.

Windows-installer, fysisk USB/DMX og ekte ESP32/WLED er ikke verifisert
i testmiljøet. Test på egen PC og med ett armatur før bruk på arrangement.
