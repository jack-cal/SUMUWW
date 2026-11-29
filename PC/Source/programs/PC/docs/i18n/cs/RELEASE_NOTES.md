# SUMUWW · Poznámky k vydání

0.57.72 · Opraveno ořezávání textu a sloupců tabulek přizpůsobením rozložení stránek, velikosti písma a zalamování řádků velikosti okna.

0.57.71 · Drobné písmo bylo zvětšeno a zvýrazněno tučně, název SUMUWW byl zvětšen a horní nabídky byly zarovnány na střed. Vedle výběru těžebního zařízení se nyní zobrazuje vybraný CPU nebo GPU.

0.57.70 · Bylo opraveno blokování polí pro platbu během těžby. Velikost textu se nyní přizpůsobuje oknu a nadpis byl zkrácen na „Stahování bloků“.

0.57.69 · Byla odstraněna duplicitní nabídka těžby. Cílový čas bloku, DGW a informace o úpravě obtížnosti se nyní zobrazují v panelu těžby na přehledu.

0.57.68 · Opraveno zalamování nadpisů a obnoven světlý i tmavý přehled, akce peněženky a ovládání převodů. Nastavení připojení lze otevřít během těžby; před použitím změn těžbu zastavte.

0.57.67 · Ověřování uzlu a těžba sdílely čas vykonávání s vykreslováním obrazovky, což zpomalovalo rozhraní. Nyní běží odděleně a změny stránek a jazyka znovu používají rozvržení a slučují překreslování.

0.57.66 · Opakované procházení bloků a vykreslování textu zpomalovalo rozhraní. Nové záznamy se nyní zpracovávají postupně a vykreslený text se ukládá do mezipaměti. Kompaktní rozvržení zarovnává svislé mongolské nabídky a omezuje zbytečné posouvání.

0.57.65 · Nabídky nyní otevírají samostatné stránky. Bylo odstraněno nadbytečné překreslování, které zpomalovalo posouvání a navigaci. Světlé a tmavé rozvržení vychází z vybraných návrhů.

0.57.64 · Opraveno ořezávání dlouhých přeložených popisků a nabídek se svislým písmem. Opraveny také chyby při použití ochrany IP a zavírání během stahování bloků.

0.57.63 · Vedle výběru jazyka zvolte světlý nebo tmavý režim. Světlý režim má nabídku vlevo, tmavý nahoře. Volba se zachová při příštím spuštění.

0.57.62 · Úvodní obrazovka nyní zobrazuje stahování bloků, počet přijatých bloků a velikost dat i počet nově ověřených bloků.

U jednoho vstupu v hodnotě 1 SMW závisí poplatek na tom, zda je potřeba vrátit drobné. Pokud jsou vstup i všechny výstupy typu P2WPKH, při sazbě 1 yugeon/vB stojí odeslání 0.99999890 SMW přesně 110 yugeon a nic nezbývá. Při odeslání 0.8 SMW ze stejného vstupu přibude výstup pro vrácení zbytku a poplatek činí 141 yugeon. Peněženka vrátí zbytek, pokud částka po odečtení poplatku dosáhne minima, které zohledňuje náklady na její pozdější utracení. Menší zbytek se započítá do poplatku zobrazeného před potvrzením. Při odhadu velikosti nativního vstupu SegWit (P2WPKH) peněženka počítá s nejvýše 71 bajty na podpis včetně typu hashe.

0.57.61 · Když za běhu aplikace změníte jazyk, změní se také ikona na hlavním panelu Windows.

Uzel běžně otevírá 10 odchozích spojení. Většina přenáší bloky i transakce. Ověřené záložní spojení může přenášet bloky a k hledání dalších uzlů lze krátce otevřít jedenácté spojení. Celkový limit je 125 spojení. Příchozích může být až 117, při 10 odchozích nejvýše 115. Aplikace pro počítač nyní zobrazuje pouze celkový počet připojených uzlů. Každý těžař sestavuje vlastní bloky. Uzel na PC předává hotové bloky a odmítá žádosti telefonu o těžební úlohy i odevzdaná řešení.

Po restartu uzel naváže na poslední blok, který sám ověřil, a ověřuje nové bloky. Pokud uložený záznam o ověření chybí nebo nesouhlasí, znovu ověří uloženou historii.

SUMUWW PC 0.57.61 · Uzel ověřuje, ukládá, předává a zpřístupňuje data řetězce.

## Formát podpisu

Volitelné SDK ve zdrojích sestavuje transakce a ověřuje dodané podpisy bez klíčů a sítě. Není to podepisovací program ani příkaz uzlu. Omezení P2WPKH platí pro formát příkladu, nikoli pro uzel. Dosavadní osobní peněženka zůstává dostupná.

## RPC a HTTP API

validateaddress kontroluje kontrolní součet a zvolenou síť. decoded_only z decoderawtransaction znamená pouze rozbor, nikoli platnost podpisu či potvrzení. OP_RETURN uchovává data pro externí programy. Uzel přidává dotazy na poplatky, kontrolu před odesláním, stav náhrady RBF a čtení dat v pořadí bloků. Náhrada se ověří před odstraněním čekajících transakcí. Vícenásobné podpisy a uzamčené výstupy jsou implementovány pro oddělené testy aktivace; ve veřejné síti zatím nejsou aktivní.

## Ověření

Po instalaci závislostí spusťte ze zdrojů python examples/node_contract.py. Veřejné testovací klíče a dočasný regtest ověřují odeslání, odmítnutí, potvrzení, reorganizaci a uchování dat. Nepoužívají se skutečné prostředky, uživatelské profily ani hardwarové podepisovače.

[Dokumentace](README.html) · [Rozhraní uzlu](EXCHANGE_INTEGRATION.html) · [RPC a HTTP API](RPC_API.html) · [Provoz uzlu](NETWORK_RUNBOOK.html) · [Ověření](EXCHANGE_EXAMPLES.html)

[Podrobná anglická reference](../../../../../EXCHANGE_INTEGRATION.html) · [API_CONTRACT.json](../../../../../API_CONTRACT.json) · [vectors.json](../../../../../examples/exchange/vectors.json)

<!-- payment-policy-20261116 -->

## Poplatky, zkontrolovaná transakce a kompatibilita

Poplatek je součet vstupů minus součet výstupů. Odhad zahrnuje výstup vrácené částky jen tehdy, když peněženka skutečně vytvoří dostatečnou vratku. Zbytek pod prahem peněženky se připočte k poplatku; výsledný poplatek a celková odepsaná částka se zobrazí ke kontrole. Sazba se udává v yugeon/vB. Virtuální velikost je váha transakce dělená čtyřmi, zaokrouhlená nahoru.

Peněženka vybere vstupy a výstupy jednou a podepíše stejný plán transakce. Po potvrzení odešle uloženou podepsanou transakci, aniž ji sestavuje znovu nebo přepočítává poplatek. Vypršelý odhad nebo mezitím utracené vstupy vyžadují novou kontrolu. Přijetí do místní fronty není potvrzením v bloku.

Pro běžné platby P2WPKH vytváří peněženka podpisy low-R a low-S dlouhé nejvýše 71 bajtů včetně bajtu SIGHASH_ALL. Jde o pravidlo podepisování a odhadu velikosti, nikoli nový limit konsensu pro jiné platné podpisy. Kratší podpis může snížit skutečnou virtuální velikost. 

<!-- /payment-policy-20261116 -->
