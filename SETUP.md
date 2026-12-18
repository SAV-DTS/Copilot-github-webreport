# Copilot TokenMeter

Een lokaal webrapport van je GitHub Copilot-verbruik en -limieten, in de stijl van TokenMeter.

Het rapport toont:
- plan, resetdatum en de status (ruimte genoeg / bijna op / op),
- premium requests: verbruik als ring, de verstreken tijd van de maand als binnenring, het tempo (binnen tempo / iets voor op de klok / loopt voor op de klok) en de resterende tijd tot de reset,
- chat en completions,
- een forecast met projectie naar de reset en een dagelijks staafdiagram,
- een billing-sectie per model (alleen als GitHub die data voor jouw account teruggeeft).

De pagina haalt elke 5 minuten de nieuwste gegevens op. Het tabblad toont het verbruik en het tempo, bijvoorbeeld `90% (tempo 57%) · Copilot TokenMeter`. Het icoon in het tabblad is een cirkel die het verbruik weergeeft, met de kleur van het tempo.

## Wat je nodig hebt

- Python 3 (alleen de standaardbibliotheek, geen pip-pakketten).
- Een GitHub-account met een Copilot-abonnement.
- Een fine-grained personal access token (stap 1).
- Een wachtwoord dat jij zelf kiest voor de login van het rapport (stap 2).

## Stap 1: maak het GitHub-token aan

1. Ga naar https://github.com/settings/personal-access-tokens/new
2. Kies **Fine-grained token**.
3. Geef het een naam (bijv. `copilot-rapport`) en een vervaldatum.
4. **Resource owner**: je eigen account.
5. **Repository access**: "Public repositories". Voeg geen repo-permissies toe.
6. Ga naar de tab **Account** (niet "Repositories") en klik op **Add permissions**.
7. Zoek op `copilot` en zet de Copilot-permissie die je account aanbiedt op **Read-only**. De naam verschilt per account. Staat er niets, gebruik dan een andere token-type of neem contact op met je beheerder.
8. Klik op **Generate token** en kopieer de waarde (begint met `github_pat_`).

**Token later vernieuwen:** verloopt het token of werkt het niet meer, dan toont het rapport zelf een invulveld (wachtwoordstijl). Plak het nieuwe token daar. Het wordt opgeslagen en nooit getoond.

Plak het token nooit in een chat, commando of logbestand.

Sla het token op in:

`%USERPROFILE%\.config\opencode\secrets\github_copilot_token.txt`

Zet alleen de waarde op één regel, zonder spaties of lege regel erachter.

## Stap 2: kies een wachtwoord voor het rapport

De service vraagt een wachtwoord voor elke pagina en voor `/api/usage`. Zonder wachtwoordbestand weigert de service alle logins. Dat is bewust zo.

Maak het bestand aan:

`%USERPROFILE%\.config\opencode\secrets\copilot_rapport_password.txt`

Zet daarin het wachtwoord dat jij kiest, op één regel. Gebruik niet het wachtwoord van een ander.

Bij de login in de browser vul je als gebruikersnaam iets willekeurigs in (bijv. `jurgen`). Alleen het wachtwoord wordt gecontroleerd.

## Stap 3: start de service

```
python copilot-rapport/server.py
```

Open daarna **http://127.0.0.1:8777** in je browser. Op hetzelfde Tailscale-netwerk is het rapport ook bereikbaar via het Tailscale-adres van je machine, zoals `http://100.x.x.x:8777`.

Start de service automatisch bij het inloggen met de Taakplanner: maak een taak die `pythonw.exe` met `server.py` start, met herstart bij een fout.

De service slaat elke 15 minuten het verbruik op in `copilot-rapport/history.json`. De grafieken worden nauwkeuriger naarmate de service langer draait. Fouten en starts staan in `copilot-rapport/server.log`.

## Hoe het werkt

- `collect()` haalt de gegevens op met het token:
  1. `GET https://api.github.com/user`: de login.
  2. `GET https://api.github.com/copilot_internal/user`: plan, reset en `quota_snapshots`. Dit endpoint is niet officieel gedocumenteerd en kan veranderen.
  3. `GET https://api.github.com/users/{login}/settings/billing/premium_request/usage`: premium-verbruik per model. Die geeft vaak HTTP 400 als het token de juiste permissie mist of het account dit niet toestaat. Het rapport toont dan een uitleg in plaats van een fout.
- Per meting worden alleen tellers opgeslagen in `history.json`, geen token.
- Het icoon in het tabblad volgt het tempo: groen binnen tempo, geel iets voor, rood loopt voor op de klok. Een stopbord betekent dat de gegevens niet opgehaald kunnen worden.

## Veiligheid

- Token en wachtwoord staan alleen in het secrets-bestand, nooit in de code of in de repo.
- De service luistert op `127.0.0.1` en het Tailscale-adres, niet op het lokale netwerk.
- Verloopt het token, dan toont het rapport "Limieten niet beschikbaar". Maak dan een nieuw token en vervang het bestand.

## Veelvoorkomende problemen

| Symptoom | Oorzaak / oplossing |
|---|---|
| "Token-bestand ontbreekt" | Het bestand staat niet op het verwachte pad. |
| Login-venster blijft terugkomen | Het wachtwoordbestand ontbreekt, of het wachtwoord klopt niet. |
| Limieten: HTTP 401 | Token ongeldig of verlopen. |
| Limieten: HTTP 403/404 | De Copilot-permissie ontbreekt of het account heeft geen Copilot-licentie. |
| Billing: HTTP 400 | Het token mist de billing-permissie. De limieten werken wel. |
| Oude versie van het rapport | Stop het oude proces op poort 8777 en start de service opnieuw. |

## Prompt voor je eigen agent

> Zet een lokaal Copilot-verbruiksrapport op volgens `copilot-rapport/README.md`. Lees de token en het wachtwoord nooit uit en toon ze niet. Start `server.py` en controleer dat `http://127.0.0.1:8777/api/usage` een antwoord geeft zonder fout voor `user` en `copilot`. Meld de status van `premiumUsage` zonder geheimen te tonen.
