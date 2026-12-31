# ACOND v Home Assistantu

Integrace čte data lokálně přes Modbus TCP. Čerpadlo má po instalaci dál na starosti vlastní regulaci. Ovládání v Home Assistantu je volitelné.

## Příprava

Potřebujete Home Assistant Core 2026.12.3 nebo novější, adresu čerpadla a aktivní Modbus TCP. Pokud ho nelze zapnout z uživatelského účtu, požádejte servis Acondu o aktivaci. Modbus nevystavujte do internetu.

Před instalací zastavte ostatní klienty Modbus pro stejné čerpadlo. Některé řídicí jednotky přijmou pouze jednoho klienta. Pokud už máte složku `custom_components/acond`, nejprve zálohujte konfiguraci a ověřte, které integraci patří. Soubory různých integrací se stejnou doménou nelze sloučit. Zkontrolujte také staré automatizace, které zapisují do registrů.

## Instalace

1. V HACS otevřete **Vlastní repozitáře** a přidejte `https://github.com/bzumik1/ha-acond` jako integraci. Stáhněte **ACOND**. Při ruční instalaci zkopírujte z vydané verze celou složku `custom_components/acond` do `/config/custom_components/acond`.
2. Restartujte Home Assistant. V nabídce **Nastavení → Zařízení a služby → Přidat integraci** vyberte **ACOND**.
3. Zadejte adresu bez předpony http, port (obvykle 502) a ID jednotky (obvykle 1). ID 2 je vyhrazeno pro kaskádu.
4. Pro 8 EVI MH vyberte **Starší (EVI)** (anglicky **Legacy**). Pokud znáte verzi mapy, použijte příslušný pevný profil z tabulky níže. Automatická detekce zkouší i rozšířené adresy, což může na některých regulátorech vyvolat chybu adresy.
5. Porovnejte teploty s displejem. Volitelné senzory druhého okruhu, bazénu, soláru nebo solanky povolte jen pro osazené příslušenství.

## Volba profilu od verze 0.2.0

Pokud vám na EVI funguje Legacy, ponechte ho. Při aktualizaci se profil, ID entit ani povolení ovládání nemění. Rozhoduje verze mapy Modbus v dokumentaci konkrétního regulátoru. I u stejné řady může aktualizace firmwaru mapu změnit.

| Profil | Regulátor nebo verze protokolu | Rozsah a ověření |
| --- | --- | --- |
| Legacy | 8 EVI MH, CP-1018, aplikace 32.1 | Nejvýše 30001–30018 a 40001–40012. Na čerpadle ověřeno čtení a změny cílů místnosti a TUV včetně verze 0.2.0. |
| v1.3 | Mapa z roku 2018 se sudými adresami | Pouze čtení, simulace |
| Pouze vstupy | Základní souvislá mapa bez čtení příkazů | Jeden dotaz FC04 na 30001–30018, bez FC03 a zápisů, simulace |
| 2.34 / 2.35 | Údaje kompresoru a poruchové kódy | Do 30024 a 40014, simulace |
| xxx.41 / AC781150 | Včetně AC781150_52_v4.3.3.0 | Do 30026 a 40016, simulace |
| 2025 | AC781180_52_v4.3.3.24 a AC781207_52_v1.0.3.2 | Do 30076 a 40021, simulace |
| Grandis 2026 | Grandis, Grandis OEM a Grandis UNI s mapou ze 7. 4. 2026 | Do 30079 a 40024 včetně diagnostiky SG Ready, simulace |

Čtyři pevné rozšířené profily vyžadují všechny uvedené bloky. U map 2025 a 2026 se vynechává rezervovaná adresa 30022. Automatická detekce zvládne i některé neúplné mapy, například když chybí souhrnné čítače a přitom jsou k dispozici denní hodnoty. Profil Rozšířený přijme i podporované bloky vyplněné nulami. Použijte ho jen v případě, že rozšířené adresy potvrzuje výrobce. [Dokumentace jednotlivých verzí](protocol.md#hardware-evidence).

**PRO a Aconomis.** Pokud regulátor poskytuje registry 30020 a 30024, můžete v možnostech vybrat výkon ve wattech pro PRO nebo otáčky kompresoru podle dokumentace. Bez jistoty ponechte hodnoty bez jednotek. Výkon a otáčky mají oddělené entity i historii. Regulátor neposkytuje spolehlivý identifikátor řady.

**SG Ready.** Na potvrzené mapě 2026 lze v seznamu entit povolit šest diagnostických údajů. Jde o vstupy SG1 a SG2, povolení SG přes Modbus, režim a limity příkonu v kW a procentech. Pokud oba bloky SG obsahují jen nuly, automatika je neaktivuje. U ověřené mapy použijte pevný profil Grandis 2026. Změna provozního režimu zachová aktuální příznaky SG. Integrace nemění limity SG, servisní parametry ani hodnoty čidel.

**Hlášení kompatibility.** V nabídce integrace stáhněte diagnostiku a do [formuláře na GitHubu](https://github.com/bzumik1/ha-acond/issues/new?template=compatibility.yml) zkopírujte pouze část `compatibility`. Obsahuje profil, rozpoznanou mapu, podporu SG a seznam klíčů registrů bez hodnot a síťových údajů. Přidejte model, verzi softwaru a údaje, které jste porovnali s panelem. Kvůli hlášení není potřeba zkoušet zápisy.

## Použití

Data se obnovují každých 5 sekund. Základní profil zobrazuje teploty, režim, regulaci, poruchu a stavy topení, ohřevu vody, odmrazování a bivalence. U 8 EVI MH nelze přes tuto mapu získat COP, příkon ani provozní hodiny. Rozšířené profily se řídí podporou firmwaru. Jejich ověření proběhlo na simulovaných datech.

Pro ovládání otevřete možnosti integrace. Po zapnutí lze u kompatibilních jednotek měnit teploty místností a TUV, režim čerpadla a typ regulace. Cíl zpátečky lze měnit při ruční regulaci. Volba vypnutí může zastavit vytápění. Před použitím automatizací ověřte chování na konkrétním zařízení.

Při výpadku zkontrolujte síť a ostatní klienty. Po změně firmwaru integraci znovu načtěte. Adresu nebo profil upravte přes **Znovu nakonfigurovat**. Po změně adresy, portu nebo ID musíte ovládání znovu povolit. Při hlášení problému připojte model a verzi softwaru. Před sdílením diagnostiky zkontrolujte provozní hodnoty.

Při odinstalaci vypněte navázané automatizace, odeberte položku v Zařízeních a službách a poté stažené soubory v HACS nebo ručně. Restartujte HA. Odstranění integrace nevrátí dříve změněné nastavení čerpadla.

[Proč vznikla tato integrace a přehled dalších projektů](related.md) · [Podporované mapy](protocol.md)

## Ověření příkazů

Od verze 0.1.3 integrace ověřuje všechny povely z HA podle platného nastavení regulátoru. Kontroluje oba pokojové okruhy, TUV, ručně zadanou zpátečku, provozní režim a regulaci. U TUV ověřuje požadovanou hodnotu v registru 30005. Na ohřátí vody v zásobníku nečeká. U provozního režimu porovnává kód z registru 30014, protože příkaz v registru 40006 používá jiné kódování.

Integrace odešle povel jednou a hned přečte výsledek. Pokud se hodnoty liší, po 0,5 s a případně po dalších 1,5 s zopakuje pouze čtení. Další příkazy z HA pro stejné čerpadlo mezitím čekají. Když nové čtení selže nebo regulátor požadavek nepotvrdí, HA ohlásí chybu. Před dalším pokusem ověřte stav na panelu. Povel se mohl projevit později. Pokud byla cílová hodnota nastavená už předem, lze potvrdit výsledný stav, ale nelze prokázat zpracování povelu.

## Požadovaná teplota se vrátí zpět

Termostat v HA ukazuje cílovou teplotu, kterou hlásí regulátor. Od verze 0.1.2 integrace po zápisu ověřuje, že se tento údaj změnil na požadovanou hodnotu. Pokud změnu nepotvrdí, ohlásí chybu. Opakuje pouze čtení. Později může teplotu změnit například časový program.

1. Na čerpadle ověřte stav **ModbusTCP O.K.** a poznamenejte si **MaxCommDataRefresh**, pokud jsou dostupné. Používejte jediného klienta Modbus. Zkontrolujte časové programy i automatizace pro stejný okruh.
2. Zapište si původní cíl. Na nástěnném termostatu jej mírně změňte, po obnově dat porovnejte s HA a vraťte zpět. Počkejte, až se údaje shodnou.
3. Pokud je to pro vaši instalaci vhodné, změňte jednou cíl v HA o 0,5 °C. Porovnejte s termostatem. Po aktualizaci stáhněte diagnostiku přes **Nastavení → Zařízení a služby → ACOND**. Obsahuje poslední odečet, historii příkazů v ní nenajdete.
4. Vraťte původní cíl a zkontrolujte obě zobrazení. Pokud to v HA nejde, použijte nástěnný termostat. Nepouštějte automatizaci, která by zápis opakovala.

V diagnostice porovnejte hodnoty v části `registers`. Vydělením deseti získáte °C.

| Okruh | Povel v holding | Platný cíl v inputs | Naměřená teplota v inputs |
| --- | --- | --- | --- |
| 1 | 40001 | 30001 | 30002 |
| 2 | 40003 | 30003 | 30004 |

Pokud se změní jen povel, regulátor zatím nepotvrdil nový cíl. Pokud oba registry vrátí původní hodnotu, změna při čtení už není vidět. Pokud se oba změní a později vrátí, poznamenejte si čas a prověřte ostatní zdroje řízení. Do registrů 40002 a 40004 nezapisujte, mohli byste nahradit hodnotu pokojového čidla.

### Ověření na 8 EVI MH

U jednotky Tecomat Foxtrot CP-1018 s verzí 32.1 uvedenou na webu regulátoru v režimu AcondTherm se změna na termostatu prvního okruhu do HA přenesla. V opačném směru jednotka s ID 1 potvrdila příjem příkazu FC06 na adrese 0 s hodnotou 240 (24,0 °C). Registry 30001 a 40001 přibližně za 0,1 s od potvrzení i po 12 s vrátily 235 (23,5 °C). Stejně se chovala při odmrazování i běžném topení. Původní cíl jsme obnovili a ověřili. Při samostatném testu se zastaveným HA jsme poslali FC16 pouze do registru 40001. Knihovna nahlásila nesoulad odpovědi s požadavkem (`Device response does not match request`). Oba registry stále ukazovaly 235. Z toho nelze usuzovat na podporu všech ostatních příkazů FC16.

FC06 zapisuje jediný registr a v odpovědi opakuje adresu a hodnotu. FC16 (šestnáctkově 0x10) zapisuje souvislou skupinu registrů a potvrzuje počáteční adresu a počet registrů. Ani jedna odpověď nezaručuje, že regulátor změnil cíl. Integrace používá pouze FC06. Při zkoušce verze 0.1.2 načetla cíl ihned, pak s odstupy 0,5 a 1,5 sekundy a ohlásila nepotvrzenou změnu. Samostatný povel pro návrat na 23,5 °C ověřením prošel. Výsledky platí pro tuto konkrétní instalaci.

Servisu sdělte model, verzi aplikace, typ regulace, okruh, použitou funkci Modbus a hodnoty obou registrů před povelem i po něm. Ověřte, zda firmware podporuje nastavení cíle s připojeným pokojovým termostatem a zda vyžaduje samostatné povolení externího řízení. Před sdílením odstraňte síťové adresy, identifikátory a osobní údaje.

### Když čtení funguje a příkazy se neprojeví

Na hlavní stránce regulátoru otevřete **ModbusTCP**. Zkontrolujte **Start komunikace**, **Server ID**, **MaxCommDataRefresh** (minuty a sekundy), stav komunikace a text chyby. Podle [popisu komunikace ACOND](https://github.com/tomcer/ha-extensions/blob/master/acond/docs/Acond_ModbusTCP%20v2.35%20-%20ENG.pdf) po vypršení intervalu regulátor použije místní hodnoty. Interval platí pro celou jednotku včetně externích čidel. Před změnou ověřte požadavky konkrétní instalace. Pohyb čítače 30017 sám nepotvrzuje obnovení časovače.

| Stav při zkoušce | Pozorování |
| --- | --- |
| Komunikace zapnutá, ID 1, interval 00:00, ModbusTCP false | HA četl živé údaje. Regulátor potvrdil FC06, cíl zůstal 235. |
| Po nastavení 00:30, ModbusTCP O.K. | Jediný povel FC06 z HA změnil 40001 i 30001 na 240. Po celých 12 sekund pozorování hlásil i HA 24 °C. Návrat přes HA na 235 prošel. |
| Po uplynutí intervalu | Stav se vrátil na false i při čtení každých pět sekund. Další pokus o 240 neprošel ověřením, oba registry zůstaly na 235. |
| Profil Starší (EVI), vypnutí a zapnutí komunikace, nové načtení integrace | Web dál hlásil ILLEGAL DATA ADDRESS a false. Přes FC04 a FC03 přitom HA dostával platné odpovědi ze základních bloků. Nový požadavek na změnu teploty se neprojevil. |
| HA zastaven, jediný klient, jeden registr na dotaz s odstupem tří sekund | Všech 13 čtení registrů 30001, 30017 a 40001 za 37 sekund uspělo. Čítač vzrostl z 98 na 125. Stav zůstal false se stejnou chybou. Test neobsahoval žádný zápis přes Modbus. Po zkoušce jsme vrátili interval na 00:00. |

U ověřené mapy s 18 vstupními a 12 holding registry vyberte **Starší (EVI)**. Automatická detekce při startu zkusí také rozsah 30019–30021, který tato jednotka odmítá. Hláška na webu zůstala i po platných čteních. Její původ ani souvislost s časovačem nejsou prokázány. Interval 00:30 proto nelze doporučit jako univerzální opravu. Neobnovujte časovač opakovanými zápisy, nepodvrhujte hodnoty čidel a nezkoušejte zápis na jiné ID.

Na hlavní stránce i na stránce ModbusTCP jsme ověřili údaj Verze 32.1. Dříve uvedenou verzi 31.9 se nepodařilo potvrdit. Teplotu jsme měnili výhradně přes FC06 z HA. Web sloužil ke kontrole a nastavení komunikace.

### Znamená 00:00 trvalý zápis?

Na testované jednotce se tak nechovalo. [Český protokol ACOND z 7. 4. 2026](https://dokumentace.acond.cz/public/AC-Z008-CZ.pdf) na první straně popisuje MaxCommDataRefresh jako dobu bez přijatých nebo odeslaných dat. Neuvádí zvláštní význam nulového intervalu. Příklady 00:00 v tabulce časů tichého režimu se netýkají časového limitu komunikace. Dokument popisuje jinou verzi softwaru, takže chování při nule nelze zaručit pro všechny regulátory.

Rozlišujte přijetí příkazu FC06, změnu platného cíle 30001 a jeho udržení po uplynutí intervalu. Ze změny cíle během prvních sekund nelze vyvodit, že nastavení vydrží. Ukládání po restartu nebo při odpojení klienta jsme neověřovali. Opakovaným zápisem cíle by HA mohl přebít ruční zásah na termostatu.

### Kontrolní zkoušky při přetrvávající chybě

- [Jiná instalace EVI](https://github.com/tomcer/ha-extensions/blob/2650981d7ba52fe8570b8a2ac15ca6ebe2254f69/acond/modbus_acond.yaml) spojovala chybu adresy se čtením FC03. Se zastaveným HA jsme proto použili jediného klienta a výhradně FC04. Všech 17 čtení rozsahu 30001–30018 v odstupu přibližně čtyř sekund během 65 sekund uspělo. Při nastavení 00:30 jsme sledovali stav déle než 30 sekund. Tentokrát jsme ani krátce nezaznamenali O.K. Vynechání FC03 tedy již existující stav neodstranilo. Příčinu jeho vzniku test neurčuje.
- Při dočasném nastavení ID 3 na regulátoru i v HA jsme ověřili platné odpovědi FC04 a FC03 na ID 3. Stav zůstal false i po více než 30 sekundách s intervalem 00:30. Změnu ID proto nedoporučujeme jako řešení. ID 2 je vyhrazeno pro kaskádu.
- Při obou zkouškách jsme pouze četli registry. Po skončení jsme ověřili ID 1, interval 00:00, profil Starší (EVI), zapnuté ovládání v HA a cíl 23,5 °C.

Pokud stav false a hlášení ILLEGAL DATA ADDRESS přetrvávají při platných odpovědích, požádejte servis o ověření, která událost ve vaší verzi obnovuje časovač a jak se po chybě adresy obnovuje příjem povelů.

### Co se stalo po vypršení intervalu na verzi 32.1

Při nové zkoušce jsme ověřili přerušení komunikace podle dvou dotazů bez odpovědi a zastavení čítače. Po zapnutí čtení pokračovalo, hláška ILLEGAL DATA ADDRESS zůstala. Následující časy od změny intervalu jsou přibližné. HA četl základní bloky každých pět sekund.

| Od změny | Pozorování |
| --- | --- |
| 0 s | Po zvýšení z 00:30 na 01:00 se objevil stav O.K. |
| 21 s | Jediným FC06 jsme změnili 40001 z 235 na 240. Regulátor potvrdil 240 také v 30001. |
| 59–62 s | Stav přešel na false. Oba registry stále ukazovaly 240. |
| 85 s | FC06 na původních 235 neprošel ověřením. Oba registry dál ukazovaly 240. |
| Po zvýšení na 01:30 | Stav O.K. se obnovil a nový FC06 vrátil oba registry na 235. |

**Přijatý cíl přetrval i ve stavu false. Problémem bylo přijetí další změny.** Čas přechodu na false odpovídal nastavení intervalu, přestože mezitím proběhla úspěšná změna cíle. Zvyšování limitu není trvalé řešení. Web v obou stavech hlásil stejnou výjimku. Nevíme, zda právě ona zastavuje obnovování časovače.

[Další 8 EVI MH s verzí 32.0](https://support.tecomat.cz/dotaz/modbustcp-bit-c4-adresy-30007-tc-status-nemeni-se) ukazuje na snímku interval 00:10. Na zkoušené verzi 32.1 při 00:10 uspělo 21 čtení FC04 po zhruba dvou sekundách za 42 sekund. Jediný klient nečetl žádný holding registr. Stav zůstal false i po jednom FC16 se stávajícím cílem 235. Po zkoušce jsme obnovili 00:00 a ověřili 23,5 °C.

#### Nesoulad odpovědi FC16

| Data PDU v šestnáctkové soustavě | Význam |
| --- | --- |
| `10 00 00 00 01 02 00 EB` | Požadavek na zápis jednoho registru od adresy 0, hodnota 235 |
| `10 00 00 00 01` | Očekávané potvrzení |
| `10 02 00 00 01` | Přijaté potvrzení s adresou 512 |

Číslo transakce, ID, funkce a počet registrů souhlasily. [Specifikace Modbus, oddíl 6.12](https://www.modbus.org/file/secure/modbusprotocolspecification.pdf) vyžaduje stejnou počáteční adresu. Odpověď nedokládá zápis na 512 a není důvod takovou adresu zkoušet. Jde o odlišný jev od výjimky 02 na webu. Integrace pro změnu teploty používá výhradně FC06.

[TECO, TXV 003 52.01, str. 33–35 a 42–44](https://www.tecomat.cz/uploads/files/DOCS/cze/TXV00352_01.pdf#page=33) rozlišuje navázání spojení, čtení, zápis, čítače zpráv a výjimek. Pro servis je důležité zjistit, který signál v aplikaci 32.1 obnovuje časovač a zda se po chybě adresy obnovuje vyhodnocování úspěšných zpráv.

### Test intervalu 04:30 na 8 EVI MH

[Komunitní návod pro jiné řady ACOND](https://github.com/pavorlechre/homeassistant-acond/blob/853ff535959456fe4f5b40a5d5ece7d6df0911f0/README.md#L84-L86) doporučuje nejméně 4 minuty a 30 sekund kvůli výpadkům spojení. Na této EVI s verzí 32.1 se spojení udrželo, ale po 270 sekundách přestaly procházet nové požadavky na teplotu.

| Čas od nastavení 04:30 | Stav regulátoru a výsledek |
| --- | --- |
| 33–48 s | Přes HA proběhl zápis 23,5 → 24,0 → 23,5 °C. Obě změny potvrdily 40001 i 30001. |
| 220–230 s | Čítač 30017 přešel z 252 na 7, stav zůstal O.K. |
| 269 s / 271 s | Při prvním odečtu O.K., při druhém false. Přes tuto hranici pokračovaly platné odpovědi FC04 a FC03 po pěti sekundách. |
| 289–295 s | FC06 potvrdil příjem požadavku na 24 °C. Oba registry zůstaly na 23,5 °C a integrace nahlásila nepotvrzený cíl. |

Na webu se po celou dobu zobrazovalo ILLEGAL DATA ADDRESS. V záznamu přes okamžik přechodu nebyla žádná výjimka Modbus. V této zkoušce neobnovil časovač ani přijatý zápis, ani pravidelné čtení. Po kontrole jsme vrátili původní 00:00. Nedoporučujeme prodlužovat interval jako náhradu opravy.

### Delší intervaly na verzi 32.1

Pole MaxCommDataRefresh dovolilo napsat `99:59`, ale po potvrzení zůstala původní hodnota. Ověřili jsme to z výchozích `00:00` i `00:30`. Hodnotu `59:59` regulátor přijal a zobrazil i po opětovném otevření stránky. Je to nejdelší námi ověřená hodnota. Přesnou horní mez výrobce jsme nezjistili. V první minutě intervalového testu potvrdily oba registry změnu z HA na 24 °C i návrat na 23,5 °C.

Test začal 30. 12. 2026 ve 14:20:04 SEČ. V 14:26:41 HA znovu změnil požadovanou teplotu z 23,5 na 23,6 °C a v 14:26:47 ji vrátil na 23,5 °C. Termostat v HA i snímač požadované teploty potvrdily oba kroky. Při pěti dalších kontrolách jsme pouze četli stav. Ve 14:36 a 15:16 čerpadlo topilo při pokojové teplotě 23,6 °C. Ve 14:47, 14:56 a 15:06 ohřívalo TUV. Zápisy jsme v těchto situacích z opatrnosti vynechali. Zápis během ohřevu TUV jsme ověřili následující den.

Interval měl uplynout v 15:20:03. V 15:21:57 web stále ukazoval `59:59`, ale hlásil `ModbusTCP false` a `Exception: ILLEGAL DATA ADDRESS`. Registry 40001 a 30001 shodně ukazovaly 235 (23,5 °C). HA měl čerstvá data a nehlásil poruchu. Čerpadlo dál topilo při 23,6 °C, proto jsme ani tehdy nezapisovali. Neznáme přesný okamžik změny stavu ani výsledek případného zápisu po uplynutí tohoto intervalu. Po obnovení původních `00:00` jsme nastavení ověřili opětovným otevřením stránky. Požadovaná teplota zůstala 23,5 °C.

V 15:31:40 jsme po obnovení `00:00` přes `climate.set_temperature` požádali o snížení z 23,5 na 23,4 °C. Čerpadlo bylo v klidu. HA ohlásil nepotvrzený zápis. Při kontrolách 6 a 12 sekund po chybě ukazoval termostat i snímač požadované teploty stále 23,5 °C. Čas poslední změny snímače zůstal stejný. Tento pokus ověřil chování při `00:00`, nikoli po vypršení ponechaného `59:59`.

### Zápis při vypnutém vytápění po výměně SD karty

Dne 31. 12. 2026 ve 13:47 SEČ při režimu HA `off` a regulaci AcondTherm prošel přes `climate.set_temperature` pokus 23,5 → 23,4 → 23,5 °C. Po každém zápisu jsme po šesti sekundách ověřili shodu cíle termostatu a zpětné vazby z registru 30001. Režim zůstal vypnutý a čerpadlo nehlásilo poruchu. Web přibližně osm minut před testem ukazoval `00:00`, `ModbusTCP false` a `No error`. Během zápisu jsme stav webu neměřili. Výsledek neprokazuje příčinu změny ani funkčnost zápisu v režimu vytápění.

### Zápis při aktivním vytápění

Dne 31. 12. 2026 v 15:08 SEČ jsme přes `select.select_option` změnili provozní režim z `off` na `heat_pump`. HA potvrdil zapnutí, chod čerpadla a stav `heating`. Při pokojové teplotě 22,8 °C jsme přes `climate.set_temperature` změnili cíl z 23,5 na 23,6 °C a poté zpět na 23,5 °C. Šest sekund po každém zápisu souhlasil cíl termostatu i údaj z registru 30001. Čerpadlo při obou kontrolách topilo bez hlášené poruchy. Regulace zůstala AcondTherm. Úspěch v obou režimech nevysvětluje dřívější selhání.

### Ověření verze 0.1.3 při ohřevu TUV

Na jednotce 8 EVI MH v profilu Legacy jsme 31. 12. 2026 v 16:16 SEČ přes HA Core 2026.12.4 změnili cíl TUV z 45,0 na 45,1 °C a zpět. Poté jsme změnili pokojový cíl z 23,5 na 23,6 °C a zpět. Šest sekund po každém zápisu se nastavení entity shodovalo se zpětnou vazbou regulátoru. Ohřev TUV zůstal aktivní a regulátor nehlásil poruchu.

U provozního režimu a regulace jsme znovu zadali platné volby TČ a AcondTherm. Ověřili jsme výsledné kódy 1 a 0 v registrech 30014 a 30015. Přechod mezi režimy, druhý okruh, ruční zpátečku a odmítnuté povely jsme v tomto testu ověřovali jen v simulaci.

### Ověření verze 0.2.0 na 8 EVI MH

Dne 31. 12. 2026 jsme aktualizovali integraci z 0.1.3 na 0.2.0 v HA Core 2026.12.4. Po restartu HA zůstal aktivní profil Legacy s povoleným ovládáním. Všech 36 entit si zachovalo identifikátory a 24 jich zůstalo povolených. Během odmrazování se odpovídajícím způsobem změnil stav termostatu a po dokončení se vrátil k vytápění.

Při vytápění jsme z HA změnili pokojový cíl z 23,5 na 23,6 °C a zpět. Poté jsme změnili cíl TUV ze 45,0 na 44,9 °C a zpět. Šest sekund po každém ze čtyř zápisů souhlasila hodnota v HA se zpětným čtením z registru 30001 nebo 30005. Čerpadlo dál topilo a nehlásilo poruchu. Provozní režim a regulaci AcondTherm jsme pouze odečetli. Ruční nastavení zpátečky je při této regulaci správně nedostupné. Přepínání režimů, druhý okruh a ruční zpátečku jsme u této verze ověřili v simulaci.
