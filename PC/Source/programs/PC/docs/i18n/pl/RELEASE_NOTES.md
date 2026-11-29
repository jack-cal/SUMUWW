# SUMUWW · Informacje o wersji

0.57.72 · Usunięto obcinanie tekstu i kolumn tabel, dostosowując układ stron, rozmiar czcionki i zawijanie wierszy do rozmiaru okna.

0.57.71 · Powiększono i pogrubiono drobny tekst, powiększono nazwę SUMUWW oraz wyśrodkowano górne menu. Obok wyboru urządzenia wydobywczego wyświetla się teraz wybrany CPU lub GPU.

0.57.70 · Naprawiono blokowanie pól przelewu podczas wydobywania. Rozmiar tekstu dostosowuje się teraz do okna, a nagłówek skrócono do „Pobieranie bloków”.

0.57.69 · Usunięto powielone menu wydobywania. Docelowy czas bloku, DGW i informacje o dostosowaniu trudności są teraz wyświetlane w panelu wydobywania na ekranie przeglądu.

0.57.68 · Poprawiono zawijanie tytułów i przywrócono jasny oraz ciemny układ przeglądu, czynności portfela i elementy przelewu. Ustawienia połączenia można otworzyć podczas wydobywania; zatrzymaj wydobywanie przed zastosowaniem zmian.

0.57.67 · Weryfikacja węzła i wydobywanie współdzieliły czas wykonywania z rysowaniem ekranu, powodując opóźnienia interfejsu. Zadania te działają teraz osobno, a zmiany strony i języka wykorzystują ponownie układy i łączą operacje odrysowywania.

0.57.66 · Wielokrotne przeglądanie bloków i rysowanie tekstu spowalniało interfejs. Nowe rekordy są teraz przetwarzane przyrostowo, a wyrenderowany tekst jest ponownie używany. Zwarty układ wyrównuje pionowe menu mongolskie i ogranicza zbędne przewijanie.

0.57.65 · Menu otwierają teraz oddzielne strony. Usunięto zbędne odrysowywanie, które spowalniało przewijanie i nawigację. Jasny i ciemny układ odpowiadają wybranym projektom.

0.57.64 · Poprawiono obcinanie długich przetłumaczonych etykiet i menu z pismem pionowym. Usunięto błędy przy stosowaniu ochrony IP i zamykaniu podczas pobierania bloków.

0.57.63 · Wybierz tryb jasny lub ciemny obok wyboru języka. W trybie jasnym menu jest po lewej stronie, a w ciemnym na górze. Wybór zostanie zachowany przy następnym uruchomieniu.

0.57.62 · Ekran startowy pokazuje pobieranie bloków, liczbę odebranych bloków i rozmiar danych oraz liczbę nowych zweryfikowanych bloków.

Przy jednym wejściu o wartości 1 SMW opłata zależy od tego, czy trzeba wydać resztę. Jeśli wejście i wszystkie wyjścia są typu P2WPKH, przy stawce 1 yugeon/vB wysłanie 0.99999890 SMW kosztuje 110 yugeon i nie pozostawia reszty. Wysłanie 0.8 SMW z tego samego wejścia wymaga dodatkowego wyjścia na resztę i zwiększa opłatę do 141 yugeon. Portfel zwraca resztę, jeśli po odjęciu opłaty pozostała kwota osiąga próg uwzględniający koszt jej późniejszego wydania. Gdy kwota jest mniejsza, wchodzi w skład opłaty wyświetlanej przed zatwierdzeniem. Dla wejścia portfela w formacie natywnego SegWit (P2WPKH) szacunek przewiduje do 71 bajtów na podpis wraz z typem skrótu.

0.57.61 · Po zmianie języka w uruchomionej aplikacji zmienia się również jej ikona na pasku zadań Windows.

Węzeł zwykle otwiera 10 połączeń wychodzących. Większość przekazuje bloki i transakcje. Sprawdzone połączenie zapasowe może przekazywać bloki. Węzeł może też na krótko otworzyć jedenaste połączenie, aby znaleźć inne węzły. Łączny limit wynosi 125. Połączeń przychodzących może być do 117, a przy 10 wychodzących do 115. Aplikacja komputerowa pokazuje teraz tylko łączną liczbę połączonych węzłów. Każde urządzenie wydobywcze tworzy własne bloki. Węzeł na komputerze rozsyła gotowe bloki i odrzuca prośby telefonu o zadania wydobywcze oraz przesyłane rozwiązania.

Po ponownym uruchomieniu węzeł wznawia pracę od ostatniego bloku, który sam zweryfikował, i sprawdza nowe bloki. Jeśli zapis weryfikacji zaginął lub jest niespójny, węzeł ponownie sprawdza zapisaną historię.

SUMUWW PC 0.57.61 · Węzeł weryfikuje, przechowuje, przekazuje i udostępnia dane łańcucha.

## Format podpisu

Opcjonalny SDK w źródłach składa transakcje i weryfikuje otrzymane podpisy bez kluczy i sieci. Nie jest programem podpisującym ani poleceniem węzła. Ograniczenie P2WPKH dotyczy formatu przykładu, nie węzła. Dotychczasowy portfel osobisty pozostaje dostępny.

## API RPC i HTTP

validateaddress sprawdza sumę kontrolną i wybraną sieć. decoded_only z decoderawtransaction oznacza jedynie odczyt struktury, nie ważność podpisu ani potwierdzenie. OP_RETURN zachowuje dane dla programów zewnętrznych. Węzeł udostępnia zapytania o opłaty, kontrolę przed wysłaniem, stan zastąpienia RBF oraz dane w kolejności bloków. Transakcja zastępująca jest sprawdzana przed usunięciem oczekujących transakcji. Wielopodpis i blokady wyjść są zaimplementowane do izolowanych testów aktywacji; nie są jeszcze aktywne w sieci publicznej.

## Weryfikacja

Po instalacji zależności uruchom python examples/node_contract.py ze źródeł. Jawne klucze testowe i tymczasowy regtest sprawdzają wysyłanie, odrzucanie, potwierdzenia, reorganizację i trwałość danych. Nie używamy rzeczywistych środków, profili użytkowników ani urządzeń podpisujących.

[Dokumentacja](README.html) · [Interfejs węzła](EXCHANGE_INTEGRATION.html) · [API RPC i HTTP](RPC_API.html) · [Obsługa węzła](NETWORK_RUNBOOK.html) · [Weryfikacja](EXCHANGE_EXAMPLES.html)

[Rozszerzona dokumentacja angielska](../../../../../EXCHANGE_INTEGRATION.html) · [API_CONTRACT.json](../../../../../API_CONTRACT.json) · [vectors.json](../../../../../examples/exchange/vectors.json)

<!-- payment-policy-20261116 -->

## Opłaty, sprawdzona transakcja i zgodność

Opłata to suma wejść pomniejszona o sumę wyjść. Oszacowanie uwzględnia wyjście reszty tylko wtedy, gdy portfel rzeczywiście tworzy resztę spełniającą jego próg. Pozostała kwota poniżej tego progu jest doliczana do opłaty; wynikowa opłata i łączne obciążenie są wyświetlane do sprawdzenia. Stawkę podaje się w yugeon/vB. Rozmiar wirtualny to waga transakcji podzielona przez cztery i zaokrąglona w górę.

Portfel wybiera wejścia i wyjścia jeden raz, a następnie podpisuje ten sam plan transakcji. Potwierdzenie wysyła zapisaną podpisaną transakcję, bez jej ponownego tworzenia i przeliczania opłaty. Wygaśnięcie wyceny lub wcześniejsze wydanie wejścia wymaga ponownego sprawdzenia. Przyjęcie do lokalnej kolejki nie oznacza potwierdzenia w bloku.

Przy zwykłych płatnościach P2WPKH portfel tworzy podpisy low-R i low-S o długości do 71 bajtów, łącznie z bajtem SIGHASH_ALL. Jest to polityka podpisywania i szacowania rozmiaru, a nie nowy limit konsensusu dla pozostałych prawidłowych podpisów. Krótszy podpis może zmniejszyć rzeczywisty rozmiar wirtualny. 

<!-- /payment-policy-20261116 -->
