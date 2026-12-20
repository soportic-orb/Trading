# Inversio — app iOS

App nativa per a iPhone feta amb Expo (SDK 58, Expo Router, TypeScript). Es connecta a l'API del
servidor **només per Tailscale**: l'API no s'exposa mai a internet.

## Pantalles

- **Inici:** estat del bot, patrimoni, P&L del dia, drawdown, gràfic d'evolució i darreres ordres.
- **Cartera:** posicions amb P&L, stop-loss i objectiu; efectiu per broker.
- **Diari:** decisions amb el raonament de cada agent i el veredicte del mòdul de risc.
- **Control:** pausa/represa, cicles manuals, conciliació amb els brokers, aturada d'emergència (doble confirmació + Face ID),
  límits de risc (afluixar demana Face ID) i univers d'actius.
- **Xat:** tutor d'inversió que coneix la cartera i el diari del bot. Només de lectura; historial de
  converses a **Converses**.
- **Fiscalitat** (des d'Inici o Cartera): informe anual (FIFO, regla dels dos mesos, models 720/721). No és assessorament fiscal.
- **Configuració:** URL del servidor i token (desats al Keychain amb `expo-secure-store`).
- **Backtesting:** estratègia contra comprar i mantenir l'S&P 500, amb resultats separats abans i
  després del tall de coneixement del model.
- **Autoavaluació setmanal:** resum de la setmana i propostes de canvi per aprovar o rebutjar
  (afluixar un límit demana Face ID). Les lliçons aprovades es poden retirar.
- **Conciliació** (a Control): estat de l'última conciliació amb IBKR i Kraken i botó per conciliar ara.

En mode live, Inici mostra **LIVE** en vermell.

Face ID (`expo-local-authentication`) es demana en obrir l'app i en tornar-hi després d'un minut en
segon pla, per reprendre el bot, per l'aturada d'emergència i per afluixar límits.

## Configuració del servidor amb Tailscale

iOS exigeix HTTPS (App Transport Security). La manera més senzilla és `tailscale serve`:

```bash
# al servidor, amb API_BIND=127.0.0.1 al .env
tailscale serve --bg 8000
```

L'API queda a `https://<servidor>.<la-teva-tailnet>.ts.net`, accessible només des de dispositius de
la teva tailnet. Instal·la Tailscale a l'iPhone i entra amb el mateix compte.

A l'app, a **Configuració**, posa aquesta URL i l'`API_TOKEN` del fitxer `.env`, i prem **Prova la
connexió**.

## Compilar i instal·lar (EAS + TestFlight)

Cal un compte d'Apple Developer i un compte d'Expo.

```bash
cd app
npm install
npx eas-cli login
npx eas-cli init          # crea el projecte i desa el projectId a app.json (necessari per a push)
```

Canvia `ios.bundleIdentifier` a `app.json` si `com.inversio.app` ja està agafat.

- **Desenvolupament** (client de desenvolupament, instal·lació directa a l'iPhone):
  `npx eas-cli build --profile development --platform ios` i després `npx expo start`.
- **Prova interna:** `npx eas-cli build --profile preview --platform ios`.
- **TestFlight:** `npx eas-cli build --profile production --platform ios` i
  `npx eas-cli submit --platform ios` (omple `submit.production.ios.ascAppId` a `eas.json`).

Les notificacions push (Expo Push) només funcionen en un dispositiu real amb una build d'EAS.
Activa-les a **Configuració → Activa les notificacions**; l'app registra el token a `POST /devices`.

## Desenvolupament

```bash
npm install
npm run typecheck
npm run lint
npx expo start
```

En mode desenvolupament a la web, Face ID es salta i la configuració es desa a `localStorage`
(només per provar la interfície; a la web les pestanyes es mostren a dalt i poden tapar el títol).
