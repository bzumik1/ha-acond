# Acond Heat Pumps v Home Assistantu

Integrace čte data lokálně přes Modbus TCP. Čerpadlo má po instalaci dál na starosti vlastní regulaci. Ovládání v Home Assistantu je volitelné.

## Příprava

Potřebujete Home Assistant Core 2026.12.3 nebo novější, adresu čerpadla a aktivní Modbus TCP. Pokud ho nelze zapnout z uživatelského účtu, požádejte servis Acondu o aktivaci. Modbus nevystavujte do internetu.

Před instalací zastavte ostatní klienty Modbus pro stejné čerpadlo. Některé řídicí jednotky přijmou pouze jednoho klienta. Pokud už máte složku `custom_components/acond`, nejprve zálohujte konfiguraci a ověřte, které integraci patří. Soubory různých integrací se stejnou doménou nelze sloučit. Zkontrolujte také staré automatizace, které zapisují do registrů.

## Instalace

1. V HACS otevřete **Vlastní repozitáře** a přidejte `https://github.com/bzumik1/ha-acond` jako integraci. Stáhněte **Acond Heat Pumps**. Při ruční instalaci zkopírujte z vydané verze celou složku `custom_components/acond` do `/config/custom_components/acond`.
2. Restartujte Home Assistant. V nabídce **Nastavení → Zařízení a služby → Přidat integraci** vyberte **Acond Heat Pumps**.
3. Zadejte adresu bez předpony http, port (obvykle 502) a ID jednotky (obvykle 1). ID 2 je vyhrazeno pro kaskádu.
4. U běžné mapy registrů zvolte automatickou detekci. Pro 8 EVI MH lze použít i základní profil Legacy. Starou mapu v1.3 se sudými adresami vyberte výslovně. Funguje pouze pro čtení. Profil Extended použijte jen při potvrzené podpoře rozšířených registrů.
5. Porovnejte teploty s displejem. Volitelné senzory druhého okruhu, bazénu, soláru nebo solanky povolte jen pro osazené příslušenství.

## Použití

Data se obnovují každých 15 sekund. Základní profil zobrazuje teploty, režim, regulaci, poruchu a stavy topení, ohřevu vody, odmrazování a bivalence. U 8 EVI MH nelze přes tuto mapu získat COP, příkon ani provozní hodiny. Rozšířené profily se řídí podporou firmwaru. Jejich ověření proběhlo na simulovaných datech.

Pro ovládání otevřete možnosti integrace. Po zapnutí lze u kompatibilních jednotek měnit teploty místností a TUV, režim čerpadla a typ regulace. Cíl zpátečky lze měnit při ruční regulaci. Volba vypnutí může zastavit vytápění. Před použitím automatizací ověřte chování na konkrétním zařízení.

Při výpadku zkontrolujte síť a ostatní klienty. Po změně firmwaru integraci znovu načtěte. Adresu nebo profil upravte přes **Znovu nakonfigurovat**. Po změně adresy, portu nebo ID musíte ovládání znovu povolit. Při hlášení problému připojte model a verzi softwaru. Před sdílením diagnostiky zkontrolujte provozní hodnoty.

Při odinstalaci vypněte navázané automatizace, odeberte položku v Zařízeních a službách a poté stažené soubory v HACS nebo ručně. Restartujte HA. Odstranění integrace nevrátí dříve změněné nastavení čerpadla.

[Proč vznikla tato integrace a přehled dalších projektů](related.md) · [Podporované mapy](protocol.md)
