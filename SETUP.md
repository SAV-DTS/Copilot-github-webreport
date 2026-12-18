# Copilot TokenMeter: zelf opzetten

Dit document is bedoeld om aan je eigen OpenCode-agent te geven. Die kan dan zelf het lokale rapport opzetten voor je eigen GitHub Copilot-account.

Het rapport toont:
- je plan en de resetdatum,
- het premium-request-verbruik (ring: verbruik, binnenring: verstreken tijd van de maand),
- chat en completions,
- een forecast met projectie naar de reset,
- een dagelijks staafdiagram van het verbruik,
- een billing-sectie per model (alleen als GitHub die data voor jouw account teruggeeft).

## Wat je nodig hebt

- Python 3 (stdlib only, geen pip-pakketten).
- Een GitHub-account met een Copilot-abonnement.
- Een fine-grained personal access token (zie stap 1).
- De map `copilot-rapport/` met `server.py`.

## Stap 1: maak het GitHub-token aan

1. Ga naar https://github.com/settings/personal-access-tokens/new
2. Kies **Fine-grained token**.
3. Geef het een naam (bijv. `copilot-rapport`) en een vervaldatum.
4. **Resource owner**: je eigen account.
5. **Repository access**: "Public repositories" is voldoende. Geen repo-permissies toevoegen.
6. Ga naar de tab **Account** (niet "Repositories") en klik op **Add permissions**.
7. Zoek naar de Copilot-permissie die je account aanbiedt (zoek op `copilot`; "Plan" is niet bij elk account beschikbaar). Zet die op **Read-only**.
8. Klik op **Generate token** en kopieer de waarde (begint met `github_pat_`).

Plak het token nooit in de chat, in een commando of in een logbestand.

## Stap 2: sla het token op

Maak het bestand aan:

`%USERPROFILE%\.config\opencode\secrets\github_copilot_token.txt`

Zet daarin alleen de token-waarde, op één regel. Op Windows is er geen chmod nodig, maar beperk de toegang tot je eigen gebruiker. Op macOS/Linux: `chmod 600`.

## Stap 3: start de service

```
python copilot-rapport/server.py
```

Open daarna **http://127.0.0.1:8777** in je browser. De ruwe JSON staat op `/api/usage`.

De service meet zelf elke 15 minuten het verbruik en slaat dat op in `copilot-rapport/history.json`. De grafieken worden dus nauwkeuriger naarmate de service langer draait.

## Hoe het werkt (voor de agent)

- `collect()` haalt drie bronnen op met het Bearer-token:
  1. `GET https://api.github.com/user`: de login.
  2. `GET https://api.github.com/copilot_internal/user`: plan, reset, en `quota_snapshots` (premium_interactions, chat, completions). Dit endpoint is niet officieel gedocumenteerd en kan veranderen.
  3. `GET https://api.github.com/users/{login}/settings/billing/premium_request/usage?year=..&month=..`: premium-verbruik per model. Die geeft vaak HTTP 400 als het token de juiste permissie mist of het account dit niet toestaat. Het rapport toont dan een uitleg in plaats van een fout.
- Per meting wordt `used`, `ent` en `pct` opgeslagen in `history.json` (alleen tellers, geen token).
- Het rapport wordt door de server gerenderd met zuivere HTML/SVG, zonder JavaScript. De pagina ververst zichzelf elke 60 seconden.

## Veiligheid

- Het token staat alleen in het secrets-bestand.
- De service luistert op `127.0.0.1`, dus niet op het netwerk.
- Verloopt het token, dan krijg je een HTTP 401 in de kaart "Limieten niet beschikbaar". Maak dan een nieuw token en vervang het bestand.

## Veelvoorkomende problemen

| Symptoom | Oorzaak / oplossing |
|---|---|
| "Token-bestand ontbreekt" | Het bestand staat niet op het verwachte pad. Controleer `%USERPROFILE%\.config\opencode\secrets\`. |
| Limieten: HTTP 401 | Token ongeldig of verlopen. Maak een nieuw token. |
| Limieten: HTTP 403/404 | De Copilot-permissie ontbreekt of het account heeft geen Copilot-licentie. |
| Billing: HTTP 400 | Het token mist de billing-permissie, of het account staat dat niet toe. Limieten blijven wel werken. |
| Oude versie van het rapport | Er draait nog een oud proces op poort 8777. Stop dat proces en start de service opnieuw. |
| Lege grafieken | Nog te weinig metingen. Die worden opgebouwd zolang de service draait. |

## Prompt voor je agent

> Zet een lokaal Copilot-verbruiksrapport op volgens `copilot-rapport/SETUP.md`. Het GitHub-token staat in `%USERPROFILE%\.config\opencode\secrets\github_copilot_token.txt`; lees het bestand niet uit en toon de waarde niet. Start `copilot-rapport/server.py` en controleer dat `http://127.0.0.1:8777/api/usage` een antwoord geeft zonder fout voor `user` en `copilot`. Meld de status van `premiumUsage` en de bron van eventuele fouten, zonder het token te tonen.
