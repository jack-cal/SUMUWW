# SUMUWW · Note di versione

0.57.72 · Corretto il taglio di testi e colonne delle tabelle adattando disposizione, dimensione dei caratteri e ritorni a capo alla finestra.

0.57.71 · Il testo piccolo è stato ingrandito e reso grassetto, il nome SUMUWW è stato ingrandito e i menu superiori sono stati centrati. Accanto al dispositivo di mining viene ora mostrata la CPU o GPU selezionata.

0.57.70 · È stato corretto il blocco dei campi di invio durante il mining. Il testo si adatta alle dimensioni della finestra e il titolo è ora “Download dei blocchi”.

0.57.69 · È stato rimosso il menu di mining duplicato. Il tempo previsto per blocco, DGW e le informazioni sulla regolazione della difficoltà sono ora nel pannello di mining della panoramica.

0.57.68 · Corretti gli a capo dei titoli e ripristinati i layout chiaro e scuro della panoramica, le azioni del portafoglio e i controlli di trasferimento. Le impostazioni di connessione si aprono durante il mining; interrompilo prima di applicare le modifiche.

0.57.67 · La verifica del nodo e il mining condividevano il tempo di esecuzione con il disegno della schermata, rallentando l’interfaccia. Ora vengono eseguiti separatamente; i cambi di pagina e lingua riutilizzano i layout e raggruppano i ridisegni.

0.57.66 · Le scansioni ripetute dei blocchi e il ridisegno del testo rallentavano l’interfaccia. I nuovi record vengono ora elaborati progressivamente e il testo renderizzato viene memorizzato nella cache. Il layout compatto allinea i menu mongoli verticali e riduce lo scorrimento superfluo.

0.57.65 · I menu aprono ora pagine separate. Sono stati eliminati i ridisegni ridondanti che rallentavano lo scorrimento e la navigazione. Le interfacce chiara e scura seguono i progetti selezionati.

0.57.64 · Le etichette tradotte lunghe e i menu con scrittura verticale non vengono più tagliati. Corretti gli errori durante l’applicazione della protezione IP o la chiusura durante il download dei blocchi.

0.57.63 · Scegli la modalità chiara o scura accanto alla selezione della lingua. La modalità chiara mostra il menu a sinistra, quella scura in alto. La scelta viene mantenuta al prossimo avvio.

0.57.62 · La schermata iniziale mostra il download dei blocchi, il numero di blocchi e il volume di dati ricevuti, oltre ai nuovi blocchi verificati.

Con un input di 1 SMW, la commissione dipende dalla presenza del resto. Se gli input e gli output sono P2WPKH e la tariffa è di 1 yugeon/vB, inviare 0.99999890 SMW costa 110 yugeon e non lascia resto. Inviare 0.8 SMW dallo stesso input aggiunge un output per il resto e porta la commissione a 141 yugeon. Il portafoglio restituisce il resto se l’importo rimasto dopo la commissione raggiunge una soglia che tiene conto del costo per spenderlo in seguito. Sotto questa soglia, il resto viene incluso nella commissione mostrata prima della conferma. Per un input del portafoglio in SegWit nativo (P2WPKH), la stima prevede fino a 71 byte per la firma, incluso il tipo di hash.

0.57.61 · Cambiando lingua mentre l’app è aperta, cambia anche l’icona nella barra delle applicazioni di Windows.

Il nodo apre normalmente 10 connessioni in uscita. La maggior parte inoltra blocchi e transazioni. Può usare una connessione di riserva verificata per i blocchi e aprirne brevemente un’undicesima per cercare altri nodi. Il limite complessivo è 125. Sono ammesse fino a 117 connessioni in ingresso, o 115 con 10 in uscita. L’app per computer ora mostra solo il numero totale di nodi connessi. Ogni dispositivo di mining costruisce i propri blocchi. Il nodo su PC inoltra i blocchi completi e rifiuta le richieste di lavoro e le soluzioni di mining inviate dal telefono.

Al riavvio il nodo riparte dall’ultimo blocco verificato localmente e controlla i nuovi blocchi. Se la verifica salvata manca o i dati non corrispondono, ricontrolla la cronologia archiviata.

SUMUWW PC 0.57.61 · Il nodo verifica, conserva, inoltra e rende consultabili i dati della catena.

## Formato di firma

L’SDK opzionale nei sorgenti costruisce transazioni e verifica firme ricevute senza chiavi né rete. Non è un programma di firma o un comando del nodo. Il limite P2WPKH riguarda il formato dell’esempio, non il nodo. Il portafoglio personale esistente resta disponibile.

## API RPC e HTTP

validateaddress controlla checksum e rete scelta. decoderawtransaction restituisce decoded_only, senza attestare validità della firma o conferma. OP_RETURN conserva dati per programmi esterni. Il nodo aggiunge consultazione delle commissioni, verifica prima dell’invio, stato delle sostituzioni RBF e lettura dei dati nell’ordine dei blocchi. La sostituzione viene verificata prima di rimuovere le transazioni in attesa. Firme multiple e output bloccati sono implementati per test isolati di attivazione; non sono ancora attivi sulla rete pubblica.

## Verifica

Installate le dipendenze, eseguire python examples/node_contract.py dai sorgenti. Chiavi pubbliche di prova e regtest temporaneo verificano invio, rifiuto, conferme, riorganizzazione e persistenza. Non vengono usati fondi reali, profili personali o dispositivi di firma.

[Documentazione](README.html) · [Interfaccia del nodo](EXCHANGE_INTEGRATION.html) · [API RPC e HTTP](RPC_API.html) · [Gestione del nodo](NETWORK_RUNBOOK.html) · [Verifica](EXCHANGE_EXAMPLES.html)

[Riferimento esteso in inglese](../../../../../EXCHANGE_INTEGRATION.html) · [API_CONTRACT.json](../../../../../API_CONTRACT.json) · [vectors.json](../../../../../examples/exchange/vectors.json)

<!-- payment-policy-20261116 -->

## Commissioni, transazione verificata e compatibilità

La commissione è la somma degli input meno la somma degli output. La stima include un output di resto soltanto se il portafoglio crea effettivamente un resto sufficiente. Un residuo inferiore alla soglia del portafoglio viene aggiunto alla commissione; la commissione risultante e l’addebito totale sono mostrati per la verifica. La tariffa è espressa in yugeon/vB. La dimensione virtuale è il peso della transazione diviso per quattro e arrotondato per eccesso.

Il portafoglio sceglie input e output una sola volta e firma quello stesso piano di transazione. La conferma invia la transazione firmata conservata, senza ricostruirla né ricalcolare la commissione. Una stima scaduta o input già spesi richiedono una nuova verifica. L’accettazione nella coda locale non equivale alla conferma in un blocco.

Per i normali pagamenti P2WPKH, il portafoglio genera firme low-R e low-S lunghe al massimo 71 byte, incluso il byte SIGHASH_ALL. È una politica di firma e di stima delle dimensioni, non un nuovo limite di consenso per altre firme valide. Una firma più corta può ridurre la dimensione virtuale effettiva. 

<!-- /payment-policy-20261116 -->
