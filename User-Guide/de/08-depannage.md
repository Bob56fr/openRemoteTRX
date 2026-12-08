# 8. Fehlersuche

## 8.1 Der erste Reflex

1. **Diagnose** (Menü 6.1): Sie sagt, was nicht stimmt und was zu tun ist.
2. **Protokoll** (Menü 6.2): Die Meldungen beginnen mit einem Code „ORT-NNNN“.
3. Jeder Code hat seine Erklärungsseite (Ursache, was zu tun ist): https://bob56fr.github.io/openRemoteTRX/erreurs/
   (Suchfeld: geben Sie den Code ein).
4. **Interaktive Fehlersuche** (vorerst auf Französisch): https://bob56fr.github.io/openRemoteTRX/depanneur/ :
   eine Frage nach der anderen (Verbindung, Ton, Senden verweigert), bis zur Lösung und zum passenden Menü.
   In der Web-Konsole öffnet der Link „Fehlersuche“ oben links sie bereits für Ihre Station ausgefüllt.

## 8.2 Häufige Probleme

| Symptom | Wahrscheinliche Ursache | Was zu tun ist |
|---|---|---|
| Die Diagnose findet den Transceiver nicht | Transceiver aus; falscher Port (der zweite Port des Transceivers, oder „Standard“ bei Yaesu); Baudrate des Transceivers anders als im Assistenten; Treiber fehlt (Windows) | einschalten; Menü 2.5 mit dem Steuerport wiederholen; die Baudrate einstellen (Datenblatt des Transceivers) |
| Kein Empfangston | Soundkarte des Transceivers vom Desktop belegt; Mikrofon für Apps gesperrt (Windows); Pegel zu niedrig (Einstellung des Transceivers, Audiopegel in Menü 2.9) | Teil 1.4; Teil 2, Reiter Windows; Datenblatt des Transceivers |
| Das Senden startet, aber nichts wird moduliert | der Transceiver nimmt in dieser Betriebsart die Stimme von seinem Mikrofon, nicht über USB (Icom: DATA MOD; Yaesu: MOD SOURCE und REAR SELECT) | Datenblatt des Transceivers, „Stimme über USB“ |
| Senden abgelehnt „Mikrofon des Funkgeräts offen“ (ORT-5119) | die Modulationsquelle des Transceivers ist in dieser Betriebsart sein Mikrofon (Icom: DATA MOD auf MIC oder MIC,USB) | DATA MOD am Transceiver auf USB stellen (Gerätedatenblatt, „Stimme über USB“); Konsolenmenü 2.11 |
| Nur DATA-Betriebsarten können senden | der Assistent hat vermerkt, dass die Stimme nicht über USB geht | den Transceiver einstellen, dann den Assistenten neu starten und „ja“ antworten |
| ALC am Maximum, Ton übersteuert | USB-Eingangspegel des Transceivers zu hoch (Icom: USB MOD Level; Yaesu: RPORT GAIN) | Teil 3.4 |
| Der Transceiver geht beim Hochfahren des PCs auf Senden | eine RTS- oder DTR-Leitung des USB-Ports steuert das Senden (Icom: USB SEND / USB Keying; Yaesu: RPTT SELECT, PC KEYING) | **USB abziehen**, diese Einstellungen auf OFF stellen (Datenblatt des Transceivers) |
| Raspberry Pi langsam, Ton abgehackt, USB des Transceivers bricht ab | Netzteil zu schwach oder Überhitzung (`vcgencmd get_throttled` anders als `throttled=0x0`) | offizielles Netzteil, Lüfter (Teil 2, Reiter Raspberry Pi) |
| „Mikrofon nicht verfügbar“ auf der Seite | Seite über HTTP geöffnet | die Adresse mit **https://** öffnen |
| Seite vom Telefon aus nicht erreichbar | Station gestoppt; Adresse geändert; Netzwerk im Profil Öffentlich (Windows) | Menü 1.1; Teil 4.1; Teil 2, Reiter Windows |
| Verbunden, aber kein Ton aus der Ferne | UDP geht nicht durch (Portfreigabe am Router) | VPN (Teil 5) |
| Abbrüche alle 15 bis 30 s | zwei Geräte mit demselben VPN-Profil | ein Profil pro Gerät |
| Senden von selbst abgeschaltet | Höchstdauer erreicht, Telefon antwortet nicht mehr, Frequenz außerhalb der Bänder, Operator vor Ort | normal: der Grund wird auf der Seite und im Protokoll angezeigt |
| Nichts antwortet mehr, Alarm „Station in Sicherheitsabschaltung“ | wiederholte Ausfälle | Teil 6.2 |
| Transceiver-Test abgelehnt: „ORT-9313 … die Station läuft“ | der Test braucht den Transceiver für sich allein | die Station stoppen (Menü 1.2), den Test wiederholen, die Station neu starten |
| Ein Werkzeug bricht ab mit „ORT-9312 … unerwarteter Fehler“ | Softwarefehler in einem unvorhergesehenen Fall (neuer Transceiver, Soundkarte…) | die Meldung nennt die Detaildatei (Ordner `plantages`): sie der Hilfeanfrage beifügen (Teil 8.3) |

## 8.3 Hilfe anfordern

1. Menü **6.3**: erstellt einen Fehlerbericht (Zip auf dem Schreibtisch, oder im Ordner des Kontos auf einem Pi ohne
   Desktop) **ohne jedes Passwort** (unter Windows wie unter Debian). In der Webkonsole holt ihn die Schaltfläche
   **„Bericht herunterladen“** direkt auf Ihren PC oder Ihr Telefon. Die Spuren der bei einem Fehler abgebrochenen
   Werkzeuge (Code ORT-9312) liegen im Ordner `plantages` des Zustandsordners der Station, und der Bericht fügt sie
   bei. Um ihn selbst zu lesen: Menü **6.6**, das den Link zum **Analysewerkzeug** gibt; Sie legen das Zip dort ab und
   die Analyse geschieht in Ihrem Browser (der Bericht wird nirgendwohin gesendet).
2. Von der Webseite aus: Abschnitt „Problem melden“ (Text vor dem Senden geprüft).
3. Öffnen Sie ein Ticket auf https://github.com/Bob56fr/openRemoteTRX/issues mit dem Formular **auf Deutsch**
   („Fehler melden“), beschreiben Sie, was Sie taten, was Sie erwarteten, was geschehen ist, und fügen Sie den Bericht
   bei.
4. **Aus der Ferne Hilfe erhalten** (Monitoring zwischen Stationen, Menü **6.5**, zuerst zu aktivieren: Teil 9): Die
   Person, die Ihnen hilft, erstellt einen Code aus 10 Zeichen und diktiert ihn Ihnen; wählen Sie beim Öffnen des Menüs „mir wird geholfen“ und geben Sie ihn bei Auswahl 2 ein
   und vergleichen Sie dann mündlich die auf beiden Seiten angezeigten **6 Ziffern**. Verschieden: Antworten Sie
   „nein“, die Verbindung wird gelöscht. Wählen Sie dann, was Sie senden („Diagnose“ empfohlen; Frequenz und
   Betriebsart nur, wenn Sie wollen). Die Person sieht dann den Zustand Ihrer Station und ihre Fehlercodes,
   **maskiert** (weder Passwort noch Adresse noch Seriennummer), und kann Sie um den Unterstützungsmodus **bitten**
   (Neuigkeiten alle 30 Sekunden, für eine begrenzte Dauer): Sie selbst nehmen an (Auswahl 4). Sie kann auf Ihrer
   Station **nichts steuern**. Sie beenden alles, wann Sie wollen (Auswahl 7). Sie kann Sie auch um Ihren
   **Fehlerbericht** bitten (den aus Punkt 1, vollständig maskiert); Sie können ihn auch selbst senden (Auswahl 5); sie verfolgt den Fortschritt auf ihrer Konsole (angefordert, angenommen, empfangen).
   Auf ihrer Seite erhält sie einen Alarm auf ihrem Telefon, wenn Ihre Station keine Neuigkeiten mehr gibt. **Fern von
   Ihrer Station** geht alles auch auf der Webseite, Rubrik „Monitoring“: Schaltfläche „Hilfe erhalten: ich habe einen
   Code“, Vergleich der 6 Ziffern, Wahl dessen, was gesendet wird, Antwort auf Anfragen, Ende.
5. **Ihren Bildschirm der Person zeigen, die Ihnen hilft** (geteilter Bildschirm, Menü **6.7**, nichts zu
   aktivieren, funktioniert sogar, bevor die Station eingerichtet ist): in der Textkonsole (Terminal oder SSH, Debian
   oder Raspberry Pi), Auswahl 1. Die Konsole zeigt einen Code aus 10 Zeichen: Diktieren Sie ihn und drücken Sie dann
   die Eingabetaste. Die Person, die Ihnen hilft, öffnet Menü 6.7, Auswahl 2 (auf ihrem PC, auch Windows) und tippt
   den Code: Sie sieht Ihre Konsole live, Ende-zu-Ende verschlüsselt über das Relais von rf-diy.com. Sie kann
   **nichts tippen**: Sie tippen selbst, was sie Ihnen sagt (zum Beispiel am Telefon). **Strg+]** beendet das Teilen
   (Ihre Konsole läuft weiter); das Beenden der Konsole beendet alles; höchstens 2 Stunden. Auch auf der
   Kommandozeile: `trx-console --partage` (Sie) und `trx-console --voir CODE` (die helfende Person). Ihr Fenster muss
   mindestens so groß sein wie Ihres (der Fenstertitel sagt es ihr).
6. **Sehen, was die Station dem Funkgerät sagt** (CAT-Aufzeichnung, Webseite, nur **Administrator**konten,
   Einstellung `[cattrace]`, standardmäßig eingeschaltet): Rubrik „CAT-Aufzeichnung“. Jede Abfrage an das Funkgerät
   (über rigctld) erscheint dort mit Name und Bedeutung des Befehls, Antwort, Dauer, Empfänger (MAIN oder SUB) und
   Zustand; die Ansichten „Auffälligkeiten und Änderungen“ und „Fehler und langsame Antworten“ zeigen das Wesentliche
   aus dem ganzen Speicher der Station, unveränderte Abfragen werden zusammengefasst; ein Klick auf
   „… Auffälligkeiten · … Fehler“ öffnet diese Abfragen. Die Aufzeichnung liest nur: Sie sendet nie etwas an das Funkgerät.
   Bei einem Fehler (Befehl abgelehnt, Gerät stumm, unstimmige Frequenz, Sicherheitsabschaltung) **hält die Station
   eine Aufzeichnung fest** (30 s davor, 10 s danach): Sie erscheint unter „Festgehaltene Aufzeichnungen“ (öffnen,
   herunterladen), und der Fehlerbericht (Punkt 1) fügt die 5 neuesten bei. „Jetzt festhalten“ hält auf Wunsch eine fest.
   Die Taste **„Frontplatte des Geräts“** zeichnet die Tasten des Geräts nach diesen Abfragen (ein, aus, Wert,
   „nie gesehen“ gestrichelt, ◆ = am Gerät geändert, Spalten MAIN / GEMEINSAM / SUB bei zwei Empfängern);
   „Abtrennen (anderer Bildschirm)“ öffnet sie in einem anderen Fenster (Pop-ups erlauben); in einer
   festgehaltenen Aufzeichnung zeigt ein Zeitregler sie zu jedem Zeitpunkt. Ein Klick zeigt Details, nie eine Aktion.
   **„Schicht B (Bytes, Diagnosemodus)“**: Wählen Sie eine Dauer (1 bis 30 Min.) und dann „Starten“, um auch die
   zwischen rigctld und dem Funkgerät ausgetauschten Bytes entschlüsselt zu sehen (Ansicht „Schicht B“); ≈ = ohne
   Abfrage des Geräts beantwortet, ⇄ = Hamlib hat für den Befehl den VFO gewechselt. Der Supervisor startet
   rigctld dafür neu (Unterbrechung von 2 bis 3 s, nur auf Empfang) und setzt es nach Ablauf oder mit „Beenden“
   zurück (diese Unterbrechung erscheint grau als „Geplanter Neustart“: Sie ist kein Fehler); gemessene Zeiten sind dann etwas länger. Hamlib 5 ist nötig (sonst meldet es die Seite).
