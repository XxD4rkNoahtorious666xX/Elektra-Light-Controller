ELEKTRA MOVING HEAD CONTROL v0.2
Kun moving heads. Ingen QLC+ eller QXF nødvendig.
Start: pakk ut og kjør Start.bat (Python må være installert).
1. Armaturmodeller > Opprett armaturmodell. Velg kanalroller i riktig rekkefølge fra armaturens DMX-manual. Pan og Tilt er obligatoriske. Legg til/fjern kanaler etter behov.
2. Verdiområder skrives eksempelvis Hvit:0-15; Rød:16-31. Bruk faktiske verdier fra manualen.
3. Moving heads > Legg til moving head. Velg modell, navn, univers og adresse. Overlapp avvises. Du kan duplisere og endre adressen.
4. Lysstyring: velg armaturer, slå på lys og velg bevegelse. Kanalstyring er individuell, bevegelse kan styres samlet.
5. DMX Monitor viser simulerte verdier. SLÅ AV ALT nullstiller simuleringen.
Data lagres i data.json ved siden av main.py. Kopier denne filen fra tidligere versjon om ønskelig.
Kun simulering. Ingen fysisk DMX sendes. GUI og fysisk utstyr er ikke testet.
