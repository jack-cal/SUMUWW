# Gebyrer, kontrollert transaksjon og kompatibilitet

SUMUWW · 2026-11-16

<!-- payment-policy-20261116 -->

## Gebyrer, kontrollert transaksjon og kompatibilitet

Gebyret er summen av inngangene minus summen av utgangene. Anslaget tar bare med en vekselutgang når lommeboken faktisk oppretter tilstrekkelig veksel. Et restbeløp under lommebokens grense legges til gebyret; det endelige gebyret og samlet belastning vises til kontroll. Satsen oppgis i yugeon/vB. Virtuell størrelse er transaksjonsvekten delt på fire, avrundet oppover.

Lommeboken velger innganger og utganger én gang og signerer den samme transaksjonsplanen. Ved bekreftelse sendes den lagrede, signerte transaksjonen uten å bygges opp på nytt eller få gebyret beregnet om. Et utløpt tilbud eller innganger som allerede er brukt, krever en ny gjennomgang. At transaksjonen er akseptert i den lokale køen, betyr ikke at den er bekreftet i en blokk.

For vanlige P2WPKH-betalinger lager lommeboken low-R- og low-S-signaturer på høyst 71 byte, inkludert SIGHASH_ALL-byten. Dette er en regel for signering og størrelsesanslag, ikke en ny konsensusgrense for andre gyldige signaturer. Kortere signaturer kan gi mindre faktisk virtuell størrelse. Foreslåtte satser bygger fortsatt på den lokale køen; en størrelsesberegning som i Bitcoin innebærer ikke bruk av Bitcoin-nettverkets gebyrsatser.

## Windows-I2P-komponent og sikkerhetskontroll

Windows-pakkene inneholder offisiell i2pd 3.0.0 med oppdaterte kontrollsummer og sertifikater for den første tilkoblingen. I den registrerte kontrollen oppdager Defender fortsatt den offisielle I2P-programfilen og det opprinnelige ZIP-arkivet som trusler. En samsvarende offisiell hash beviser verken sikkerhet eller et falskt utslag. Et lokalt filunntak gjelder bare på PC-en der det er registrert; den offentlige pakken legger det ikke til. Andre datamaskiner kan blokkere de samme filene.

## Kompatibilitet for Android-signering

Lommebokens filformat, adresser og eksisterende mynter er uendret. Den eksisterende krypterte sikkerhetskopien kan gjenopprettes i den nye appen, slik at samme lommebok fortsatt kan brukes. Android-noden 0.6.103 og lommeboken 1.1.14 bruker en ny signeringsnøkkel for utgivelsen. De kan ikke erstatte en installasjon signert med en annen nøkkel. Behold den gamle appen og dataene til du har en kryptert sikkerhetskopi av lommeboken og en fungerende gjenopprettingsmetode. Ikke avinstaller den gamle appen bare for å tvinge gjennom en oppdatering.

<!-- /payment-policy-20261116 -->

Når noden har mottatt et gyldig versjonssvar, får motparten tid til å sende en bekreftelse. Hvis to utgående forbindelser går til samme node, holdes en tilgjengelig rute åpen til synkroniseringen er ferdig over en av dem. Den innebygde selvtesten godtar en blokk med gyldig arbeidsbevis før forbindelsesbeviset er tilgjengelig. Deretter kontrollerer den de tre vitnenes signaturer, videresendingen av beviset og at det er bevart etter omstart.
