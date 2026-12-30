# Light Wrapper für Home Assistant

[English](README.md) | **Deutsch**

Fasst mehrere physische Lichter zu **einer** Lichtentität zusammen, die sich wie ein normales Licht verhält (Ein/Aus, Helligkeit, Farbtemperatur, Farben, Effekte, Übergänge). Dazu kommen optionale **Standardwerte** für Helligkeit und Farbtemperatur, die beim Einschalten ohne Parameter verwendet werden, sowie **Standard-Übergangszeiten** für Ein- und Ausschalten, global oder pro Gruppe. Optional schaltet sich eine Gruppe über **Bewegungsmelder oder Präsenzsensoren** selbst ein und aus und berücksichtigt dabei Lichtsensoren im Raum und außen sowie die Rollos des Raums, und sie arbeitet als **Lichtwecker**, der vor einer Weckzeit langsam heller wird, mit einem Weckzeit-Sensor oder zusammen mit **Sleep as Android**.

## Installation

### Über den Marketplace bzw. HACS

HACS ist als **Marketplace** fest in Home Assistant eingebaut (**Einstellungen → Marketplace**); eine eigene HACS-Installation ist nicht nötig.

Die Schaltflächen unten öffnen die passende Seite direkt in deinem Home Assistant (über [My Home Assistant](https://my.home-assistant.io); beim ersten Aufruf fragt die Seite nach der Adresse deiner Instanz).

**Repository hinzufügen und installieren**

[![Repository im Marketplace bzw. in HACS öffnen](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=lars-a&repository=light_wrapper&category=integration)

1. Auf die Schaltfläche klicken; sie öffnet den Marketplace. Die Frage, ob das Repository `lars-a/light_wrapper` hinzugefügt werden soll, mit **Hinzufügen** bestätigen.
2. **Light Wrapper** öffnen, auf **Herunterladen** klicken und die neueste Version wählen.
3. Home Assistant neu starten.

Ohne Schaltfläche fügst du das Repository `https://github.com/lars-a/light_wrapper` (Typ **Integration**) mit **Einstellungen → Marketplace → Per Link hinzufügen** hinzu.

**Integration einrichten**

[![Integration einrichten](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=light_wrapper)

4. Auf die Schaltfläche klicken (oder **Einstellungen → Geräte & Dienste → Integrationen → Integration hinzufügen → Light Wrapper**) und Namen, Lichter und (optional) Bereich und Standardwerte eingeben. Damit ist die erste Lichtgruppe angelegt; der Eintrag **Globale Einstellungen** entsteht dabei mit.

**Weitere Lichtgruppen anlegen**

[![Integration öffnen](https://my.home-assistant.io/badges/integration.svg)](https://my.home-assistant.io/redirect/integration/?domain=light_wrapper)

5. Auf der Seite der Integration (**Geräte & Dienste → Light Wrapper**) **Lichtgruppe hinzufügen** wählen.
   Der Bereich wird dem Gerät der Gruppe beim Anlegen zugewiesen. So entstehen die Entity-IDs gleich mit dem Bereich (z. B. `light.kuche_deckenlicht`). Später änderst du den Bereich direkt am Gerät.

Die Seite der Integration zeigt je Lichtgruppe einen Eintrag und die globalen Einstellungen:

* **Eine Lichtgruppe**: Über **Konfigurieren** (Zahnrad) änderst du Name, Lichter und Standardwerte. Jede Gruppe hat ein eigenes Gerät. Beim Löschen des Eintrags verschwinden auch ihr Gerät und ihre Entitäten.
* **Globale Einstellungen**: Über **Konfigurieren** stellst du die Standard-Übergangszeiten für alle Gruppen ein. Diesen Eintrag gibt es nur einmal; löschst du ihn, entsteht er beim Anlegen der nächsten Gruppe neu.

**Update von 0.19 oder älter:** Die Lichtgruppen standen bisher unter einem Eintrag **Lichtgruppen**. Beim ersten Start bekommt jede ihren eigenen Eintrag, der alte wird entfernt. Entity-IDs, Namen, Bereiche und Verlauf bleiben erhalten. Zurück auf eine ältere Version geht es danach nur über eine Sicherung; lege deshalb vor dem Update eine an.

**Updates**

Neue Versionen erscheinen unter **Einstellungen → Updates** und im Marketplace. Nach dem Update Home Assistant neu starten.

### Manuell

Den Ordner `custom_components/light_wrapper` nach `<config>/custom_components/light_wrapper` kopieren, Home Assistant neu starten und weiter mit Schritt 4 („Integration einrichten“).

Benötigt Home Assistant 2026.11 oder neuer. Light Wrapper 0.21 und älter laufen auch mit 2026.6.

## Was angelegt wird

Pro Lichtgruppe entsteht ein Gerät mit:

| Entität | Zweck |
|---|---|
| `light.<name>` | Die Lichtgruppe |
| `number.<name>_standard_helligkeit` | Standard-Helligkeit in % (nur wenn aktiviert) |
| `number.<name>_standard_farbtemperatur` | Standard-Farbtemperatur in K (nur wenn aktiviert; nicht verfügbar, wenn keines der Lichter Farbtemperatur kann) |
| `number.<name>_standard_ubergangszeit_einschalten` | Eigene Übergangszeit beim Einschalten in s (nur wenn aktiviert) |
| `number.<name>_standard_ubergangszeit_ausschalten` | Eigene Übergangszeit beim Ausschalten in s (nur wenn aktiviert) |
| `switch.<name>_standardwerte_auch_wenn_an` | Standardwerte auch bei schon eingeschalteter Gruppe anwenden (standardmäßig an, siehe unten) |
| `switch.<name>_bewegungssteuerung` | Bewegungssteuerung pausieren oder fortsetzen (nur mit Bewegungsmeldern, standardmäßig an) |
| `number.<name>_bewegung_nachlaufzeit` | Nachlaufzeit der Bewegungssteuerung in s (nur mit Bewegungsmeldern) |
| `number.<name>_bewegung_einschalten_unter_im_raum` | Bewegung schaltet nur unter dieser Helligkeit im Raum ein, in lx (nur mit Lichtsensor im Raum) |
| `number.<name>_bewegung_einschalten_unter_aussen` | Bewegung schaltet nur unter dieser Helligkeit außen ein, in lx (nur mit Lichtsensor außen) |
| `number.<name>_bewegung_ausschalten_uber_aussen` | Schaltet über dieser Helligkeit außen aus, in lx (nur mit Lichtsensor außen) |
| `number.<name>_rollos_mindestens_offen` | So weit müssen die Rollos offen sein, damit der Außensensor zählt, in % (nur mit Außensensor und Rollos) |
| `binary_sensor.<name>_lichtwecker_aktiv` | An, solange der Lichtwecker läuft (nur mit Lichtwecker) |
| `switch.<name>_lichtwecker` | Lichtwecker pausieren oder fortsetzen (nur mit Lichtwecker, standardmäßig an) |
| `number.<name>_lichtwecker_dauer` | Dauer des Lichtweckers in min (nur mit Lichtwecker) |
| `number.<name>_lichtwecker_helligkeit_smarte_phase` | Helligkeit zu Beginn der smarten Weckphase in % (nur mit Sleep as Android) |
| `number.<name>_lichtwecker_start_helligkeit` / `_end_helligkeit` | Start- und End-Helligkeit des Lichtweckers in % (nur mit Lichtwecker) |
| `number.<name>_lichtwecker_start_farbtemperatur` / `_end_farbtemperatur` | Start- und End-Farbtemperatur des Lichtweckers in K (nur mit Lichtwecker; nicht verfügbar, wenn keines der Lichter Farbtemperatur unterstützt) |

Die Entity-IDs hängen von der Systemsprache von Home Assistant ab; hier für Deutsch.

Über die Number-Entitäten kannst du die Werte im Dashboard oder per Automation ändern, zum Beispiel tagsüber kühl und hell, abends warm und gedimmt. Aktivieren oder deaktivieren lassen sich die Standardwerte im Bearbeiten-Dialog der Gruppe über die Schalter „… verwenden“; den Wert selbst stellst du dort per Slider ein.

Der Bereich der Standard-Farbtemperatur ist der **gemeinsame Bereich** aller Lichter mit Farbtemperatur. Bei einer Lampe mit 2200–6500 K und einer mit 2700–5000 K geht er also von 2700 bis 5000 K, und jeder Wert passt für alle Lampen. Weitere Regeln:

* Lichter ohne Farbtemperatur zählen nicht mit.
* Sind die Lichter noch nicht bekannt, gilt 2000–6500 K. Das betrifft auch das Formular beim Anlegen, weil dort noch keine Lichter gewählt sind.
* Überschneiden sich die Bereiche gar nicht, gilt der Gesamtbereich.
* Liegt ein eingegebener Wert außerhalb des Bereichs der gewählten Lichter, wird er beim Speichern auf den nächsten passenden Wert gesetzt.

## Aktion `light_wrapper.set_defaults`

Ändert die Standardwerte einer oder mehrerer Lichtgruppen direkt an ihren Lichtentitäten, zum Beispiel in einer Automation:

```yaml
action: light_wrapper.set_defaults
target:
  entity_id:
    - light.wohnzimmer
    - light.flur
data:
  default_brightness_pct: 40
  default_color_temp_kelvin: 2700
  default_transition_on: 1.5
  default_transition_off: 3
```

* Die Parameter heißen wie die Attribute der Lichtentität. Alle sind optional, aber mindestens einer muss angegeben sein.
* Ein Wert setzt den Standardwert und schaltet ihn bei Bedarf ein (die Number-Entität der Gruppe entsteht dann). `null` schaltet den Standardwert ab.
* Die Farbtemperatur wird auf den gemeinsamen Bereich der Lichter der Gruppe begrenzt; Übergangszeiten werden auf 0,1 s gerundet.
* Geändert werden nur die eigenen Übergangszeiten der Gruppe, nicht die globalen.

## Globale Einstellungen

Die globalen Einstellungen öffnest du über **Konfigurieren** am Eintrag **Globale Einstellungen**. Sie legen Standard-Übergangszeiten für **alle** Lichtgruppen fest, getrennt für Ein- und Ausschalten (je 0–10 s in 0,1-s-Schritten). Für jede aktivierte Übergangszeit gibt es eine Number-Entität am Gerät **Light Wrapper Globale Einstellungen** (`number.light_wrapper_globale_einstellungen_standard_ubergangszeit_einschalten` bzw. `…_ausschalten`).

Jede Gruppe kann in ihrem Bearbeiten-Dialog mit „Eigene Übergangszeit … verwenden“ einen eigenen Wert festlegen. Der eigene Wert geht vor; ohne eigenen Wert gilt der globale, und ohne beides wird keine Übergangszeit gesendet.

Eine Übergangszeit von 0 s wird ausdrücklich als `transition: 0` gesendet. Das ist nicht dasselbe wie keine Übergangszeit: Lampen mit eigenem, eingebautem Übergang schalten dann sofort.

## Verhalten beim Ein- und Ausschalten

* Der Schalter **„Standardwerte auch wenn an“** (im Bearbeiten-Dialog der Gruppe oder als Switch-Entität) ist standardmäßig **an**. Dann setzt ein `turn_on` **ohne Parameter** die Standardwerte auch bei schon eingeschalteter Gruppe. Nur `transition` darf zusätzlich angegeben sein. Kommt eine Helligkeit oder Farbe mit, gilt das normale Verhalten: Bei eingeschalteter Gruppe wird nur der angegebene Wert geändert. Ein Helligkeits-Slider im Dashboard setzt also nicht nebenbei die Farbtemperatur zurück.
* Ist der Schalter **aus**, greifen Standardwerte nur, wenn die Gruppe **vorher aus** war. Ein `turn_on` auf ein schon eingeschaltetes Licht ändert dann nichts an Helligkeit oder Farbe.
* Die **Standard-Helligkeit** wird verwendet, wenn keine Helligkeit angegeben ist (`brightness`, `brightness_pct`, `brightness_step`, `white`).
* Die **Standard-Farbtemperatur** wird verwendet, wenn keine Farbe angegeben ist (`color_temp_kelvin`, `hs_color`, `rgb_color`, `xy_color`, `white`, `effect` …). Sie geht nur an Mitglieder, die Farbtemperatur unterstützen, und wird auf deren Bereich begrenzt.
* War die Gruppe aus, werden beide Werte unabhängig voneinander geprüft: `light.turn_on` mit nur `brightness_pct: 30` setzt dann trotzdem die Standard-Farbtemperatur.
* `transition` und `flash` werden immer durchgereicht.
* Die **Standard-Übergangszeit** wird bei jedem `turn_on` bzw. `turn_off` ohne `transition` und ohne `flash` verwendet, auch wenn die Gruppe schon an ist (z. B. beim Ändern der Helligkeit). Sie geht nur an Mitglieder, die Übergänge unterstützen.
* Manche Lichter melden ihre Fähigkeiten (Farbtemperatur und deren Bereich, Übergänge, Effekte) nur, solange sie an sind, oft auch nicht gleich nach dem Einschalten. Light Wrapper merkt sich, was jedes Mitglied im eingeschalteten Zustand meldet, auch über Neustarts hinweg, und kombiniert es immer mit dem, was das Licht gerade meldet. Wird ein Licht aus allen Gruppen entfernt, wird das Gemerkte verworfen. Ein solches Licht bekommt die Standard-Farbtemperatur und Übergangszeit, sobald es einmal bei geladenem Light Wrapper an war.
* Solche Lichter ignorieren oft auch die Farbtemperatur im Befehl, mit dem sie eingeschaltet werden. Light Wrapper wartet deshalb, bis ein Licht, das aus war, seine Farbtemperatur-Unterstützung wieder meldet (höchstens 10 s). Zeigt es dann nicht die gewünschte Farbtemperatur, bekommt es ein zweites `turn_on` nur mit der Farbtemperatur. Das läuft im Hintergrund; ein späterer Befehl mit Farbe oder das Ausschalten der Gruppe bricht es ab. Lichter, die ihre Fähigkeiten auch im ausgeschalteten Zustand melden, sind nicht betroffen.

## Bewegungssteuerung

Im Abschnitt **Bewegungssteuerung** des Gruppen-Dialogs wählst du Bewegungsmelder oder Präsenzsensoren (`binary_sensor` mit der Geräteklasse motion, occupancy oder presence). Ohne Sensoren hat die Gruppe keine Bewegungssteuerung.

* **Einschalten:** Meldet einer der Sensoren Bewegung und ist die Gruppe aus, wird sie eingeschaltet, mit ihren Standardwerten und Übergängen wie bei einem `light.turn_on` ohne Parameter.
* **Ausschalten:** Hat keiner der Sensoren während der **Nachlaufzeit** (ohne eigene Einstellung 120 s) Bewegung gemeldet, wird die Gruppe ausgeschaltet.
* **Von Hand hat Vorrang:** Die Bewegungssteuerung schaltet nur aus, was sie selbst eingeschaltet hat. Schaltest du die Gruppe (oder eines ihrer Lichter) selbst ein, bleibt sie an. Schaltest du sie bei Bewegung aus, bleibt sie aus, bis keine Bewegung mehr erkannt wird. Ob die Bewegungssteuerung die Gruppe eingeschaltet hat, zeigt das Attribut `turned_on_by_motion` des Lichts; es bleibt über Neustarts erhalten.
* **Lichtsensoren** (optional, `sensor` mit der Geräteklasse illuminance): einer für den Raum und einer für außen. Bewegung schaltet nur ein, wenn jeder Sensor, der zählt, weniger als seinen Schwellwert meldet. Ist ein Sensor nicht verfügbar, gilt es als dunkel.
  * **Sensor im Raum:** Er misst das eigene Licht mit und entscheidet deshalb nur über das Einschalten (**„Einschalten unter (im Raum)“**, ohne eigene Einstellung 30 lx). Eine Minute nach dem Ausschalten gilt noch der Wert von vor dem Einschalten, weil der Sensor das Licht eventuell noch anzeigt.
  * **Außensensor:** Er hat einen eigenen Schwellwert zum Einschalten (**„Einschalten unter (außen)“**, ohne eigene Einstellung 500 lx). Bei Bewegung wird die Gruppe auch ausgeschaltet, wenn er mehr als **„Ausschalten über (außen)“** meldet (ohne eigene Einstellung 1500 lx; muss größer als der Einschalt-Schwellwert sein). Wird es bei Bewegung wieder dunkel genug, schaltet sie wieder ein.
* **Rollos** (optional, nur mit Außensensor): Der Außensensor zählt nur, solange alle Rollos mindestens **„Rollos mindestens offen“** geöffnet sind (ohne eigene Einstellung 50 %; 0 %: Rollos spielen keine Rolle). Sonst wird er ignoriert: Es gilt als dunkel, und wegen Helligkeit wird nicht ausgeschaltet. Die Position kommt aus `current_position` des Rollos; ein Rollo ohne Position gilt als 100 %, solange es `open` ist, sonst als 0 %. Nicht verfügbare Rollos zählen nicht. Den Sensor im Raum betreffen die Rollos nicht.
* **Update von 0.17:** Ein Sensor, der als „nicht im Raum“ eingestellt war, wird zum Außensensor, mit seinen Schwellwerten und Number-Entitäten (deren Entity-IDs bleiben).
* Der Schalter **„Bewegungssteuerung“** pausiert die Bewegungssteuerung, ohne ihre Einstellungen zu ändern; eine laufende Nachlaufzeit wird abgebrochen. Nachlaufzeit und Schwellwerte lassen sich über ihre Number-Entitäten ohne Neuladen ändern.

## Lichtwecker

Im Abschnitt **Lichtwecker** des Gruppen-Dialogs legt die **Quelle** fest, woher der Wecker kommt; der Dialog zeigt nur die Felder der gewählten Quelle, die Einstellungen der anderen bleiben erhalten.

* **Weckzeit-Sensor** (Standard): ein `sensor` mit Geräteklasse Zeitstempel, z. B. der nächste Wecker aus der Home-Assistant-Companion-App. Ohne Sensor hat die Gruppe keinen Lichtwecker.
* **Sleep as Android**: das Gerät der [Integration Sleep as Android](https://www.home-assistant.io/integrations/sleep_as_android/); siehe unten.

Das Folgende gilt für den Weckzeit-Sensor. Sleep as Android teilt sich damit die Werte (Dauer, Helligkeit, Farbtemperatur), die Person zu Hause, den Schalter „Lichtwecker“ und die Regeln „Nur wenn aus“ und „Ausschalten“.

* **Ablauf:** Die **Dauer** (1–60 min, sofern nicht anders eingestellt 30) vor der Weckzeit schaltet sich die Gruppe mit **Start-Helligkeit** und **Start-Farbtemperatur** ein und ändert sich schrittweise (alle 15 s, mit Übergang bei Lichtern, die das unterstützen) bis zur **End-Helligkeit** und **End-Farbtemperatur**, die sie zur Weckzeit erreicht. Danach bleibt sie an. Die Farbtemperatur geht nur an Lichter, die sie unterstützen (begrenzt auf ihren Bereich).
* **Nur wenn aus:** Ist die Gruppe zum Startzeitpunkt schon an (z. B. weil du schon wach bist), startet der Lichtwecker nicht. Eine Gruppe, die noch von einem vorherigen Lichtwecker an ist, gilt als aus.
* **Ausschalten** der Gruppe beendet einen laufenden Lichtwecker. Ob er läuft, zeigt das Attribut `wakeup_active` des Lichts; ein Lichtwecker, der vor einem Neustart lief, läuft danach weiter.
* **Person zu Hause** (optional, `person`, `device_tracker`, `binary_sensor` oder `input_boolean`): Der Lichtwecker startet nur, wenn sie `home` bzw. `on` ist. Geprüft wird zum Startzeitpunkt.
* **Änderungen der Weckzeit:** Eine neue Weckzeit plant den Lichtwecker neu. Hat ihr Zeitfenster schon begonnen, startet er sofort an der Stelle, die er bis jetzt erreicht hätte. Wird der Sensor nicht verfügbar (kein Wecker gestellt), entfällt ein geplanter Lichtwecker.
* Der Schalter **„Lichtwecker“** pausiert den Lichtwecker, ohne seine Einstellungen zu ändern (z. B. im Urlaub): Ein laufender Lichtwecker endet, und solange er aus ist, startet keiner. Wird er während des Zeitfensters wieder eingeschaltet, startet der Lichtwecker sofort. Dauer, Helligkeit und Farbtemperatur lassen sich über ihre Number-Entitäten ohne Neuladen ändern; ein laufender Lichtwecker macht mit den neuen Werten weiter.
* **Neustart ab Sprung um** (optional, 0–60 min): Der Wecker vom Handy springt beim Schlummern nach hinten und erst beim Abschalten auf den nächsten Tag. Hat der Lichtwecker schon begonnen, wird eine neue Weckzeit, die weniger als diesen Wert nach der vorherigen liegt, ignoriert; Schlummern startet ihn also nicht neu. Ohne diesen Wert (0) startet jede neue Weckzeit den Lichtwecker wieder mit den Startwerten.

### Mit Sleep as Android

Richte den Webhook wie in der Dokumentation der Integration beschrieben ein und aktiviere in der App die Ereignisse für Wecker und smartes Aufwecken.

* **Smarte Weckphase:** Sleep as Android kündigt sie 45 Minuten vorher an. Die **Dauer** zählt dann ab Beginn der Phase zurück (höchstens 45 min); dort ist die **Helligkeit zu Beginn der smarten Phase** (40 %) erreicht, danach geht es bis zur Weckzeit zu den Endwerten.
* **Kein smarter Wecker** (oder die Ankündigung fehlt): Der Lichtwecker startet die Dauer vor der Weckzeit, wie mit einem Sensor.
* **Wecker klingelt:** Auch wenn er früher klingelt, sind die Endwerte innerhalb des **Übergangs beim Klingeln** (60 s) erreicht.
* **Schlummern:** Licht weiterlaufen lassen (Standard), auf eine eigene Helligkeit dimmen (die Farbtemperatur bleibt) oder ausschalten. Klingelt der Wecker wieder, geht es auf die Endwerte.
* **Wecker beendet:** Licht anlassen (Standard) oder ausschalten. Auch Überspringen des Weckers oder Abstellen vor dem Klingeln beendet den Lichtwecker.
* **Von Hand ausgeschaltet:** Die Gruppe bleibt aus, bis dieser Wecker beendet ist, auch nach dem Schlummern.
* Der Lichtwecker läuft (`wakeup_active`), bis der Wecker beendet ist, höchstens eine Stunde nach dem letzten Wecker-Ereignis.

## Aktivität

Schaltet die Bewegungssteuerung oder startet der Lichtwecker, nennt die Aktivitätenliste von Home Assistant den Grund, z. B. „Bewegungssteuerung: Bewegung an Flur“, „Bewegungssteuerung: keine Bewegung seit 120 s“, „Bewegungssteuerung: draußen hell genug (1600 lx)“ „Lichtwecker (Weckzeit 07:00)“ oder mit Sleep as Android „Lichtwecker: Wecker klingelt“, „Lichtwecker: Schlummern“ und „Lichtwecker: Wecker beendet“. Die Zustandsänderungen der Gruppe und ihrer Lichter werden diesem Eintrag zugeordnet. Die Texte sind deutsch, wenn Home Assistant auf Deutsch eingestellt ist, sonst englisch. Für eigene Automationen gibt es die zugehörigen Ereignisse `light_wrapper_motion` und `light_wrapper_wakeup`.

## Zustand der Gruppe

* **An**, sobald mindestens ein Mitglied an ist; **nicht verfügbar**, wenn alle Mitglieder nicht verfügbar sind.
* Mit **„Erst an, wenn alle Lichter an sind“** (im Bearbeiten-Dialog der Gruppe, standardmäßig aus) ist die Gruppe erst an, wenn alle Mitglieder an sind. Nicht verfügbare oder unbekannte Mitglieder zählen nicht mit. Solange nur einige Mitglieder an sind, gilt die Gruppe als aus; ein `turn_on` setzt dann die Standardwerte wie beim Einschalten.
* Helligkeit, Farbtemperatur und Farben sind der Mittelwert der eingeschalteten Mitglieder.
* Unterstützte Farbmodi und Features sind die Vereinigung aller Mitglieder. Als aktueller Farbmodus gilt der häufigste unter den eingeschalteten Mitgliedern.
* Das Attribut `entity_id` listet die Mitglieder, wie bei normalen Gruppen.
* Mit **„Mitglieder ausblenden“** (im Bearbeiten-Dialog der Gruppe, standardmäßig aus) werden die Lichter der Gruppe in der Oberfläche ausgeblendet, wie bei Gruppen-Helfern. Sie werden wieder eingeblendet, wenn die Einstellung abgeschaltet, ein Licht aus der Gruppe entfernt oder die Gruppe gelöscht oder deaktiviert wird. Selbst ausgeblendete Lichter bleiben ausgeblendet.
* **Gruppe deaktivieren:** Wähle ⋮ → **Deaktivieren** am Eintrag der Gruppe (oder an ihrem Gerät); damit sind alle Entitäten der Gruppe deaktiviert. Solange sie deaktiviert ist, werden die Lichter der Gruppe wieder eingeblendet (außer eine andere aktive Gruppe blendet sie aus) und nach dem Aktivieren wieder ausgeblendet.
* **„Icon wenn an“** und **„Icon wenn aus“** (im Bearbeiten-Dialog der Gruppe, optional) legen das Icon der Gruppen-Lichtentität je Zustand fest; das Icon für aus gilt auch, solange der Zustand unbekannt ist. Ist eins nicht gesetzt, gilt das Standard-Icon `mdi:lightbulb-group`. Ein direkt an der Entität eingestelltes Icon hat Vorrang.
* Aktive Standardwerte der Gruppe stehen zusätzlich als Attribute an der Lichtentität (`default_brightness_pct`, `default_color_temp_kelvin`, `default_transition_on`, `default_transition_off`). Globale Übergangszeiten erscheinen dort nicht.

## Fehlende Entitäten

Wird ein Licht, Sensor, Rollo oder eine Person, die in einer Gruppe eingestellt ist, gelöscht, umbenannt oder deaktiviert, erscheint unter **Einstellungen → Reparaturen** eine Meldung, je Gruppe eine, mit Name und Bereich der Gruppe und diesen Entitäten sowie einem Link zum Eintrag der Gruppe. Bearbeite die Gruppe oder stelle die Entitäten wieder her; die Meldung verschwindet dann von selbst. Entitäten, die nur nicht verfügbar sind (z. B. ein am Wandschalter ausgeschaltetes Licht), werden nicht gemeldet, ebenso wenig deaktivierte Gruppen.

## Debug-Protokollierung

Um zu sehen, was die Integration tut (Befehle an die Lichter, angewendete Standardwerte und Übergänge, der zweite Farbtemperatur-Befehl, gemerkte Fähigkeiten, ausgeblendete Mitglieder, fehlende Entitäten, Neuladen, Entscheidungen von Bewegungssteuerung und Lichtwecker, die Ereignisse von Sleep as Android), aktiviere auf der Seite der Integration **Debug-Protokollierung aktivieren** oder ergänze in der `configuration.yaml`:

```yaml
logger:
  logs:
    custom_components.light_wrapper: debug
```

## Lizenz

[MIT](LICENSE)
