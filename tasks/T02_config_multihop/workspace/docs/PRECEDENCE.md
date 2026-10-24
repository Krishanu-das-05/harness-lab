# How settings are resolved

Each setting is resolved per environment. The highest-precedence source wins:

1. `deploy/<env>.env` variables, named `<SERVICE>_<SETTING>` (for example `SEARCH_HOST`).
2. `config/env/<env>.ini`
3. `config/base.ini`

Environment names: `staging`, `prod`.
