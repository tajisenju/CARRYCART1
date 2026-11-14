# CarryCart — Local finds, delivered.

CarryCart is a Jamaica-focused marketplace with customer, driver, and owner roles. This repository is private and is being prepared for the Python website and Android release source.

## Deployment status

**Not live yet.** The full application source has not yet been uploaded to this repository. Do not deploy until `app.py`, the `static/` directory, tests, and the remaining project files are present.

The complete local project archive is `CarryCart_COMPLETE_PROJECT_v1_1.zip`, previously prepared in ChatGPT. Extract the `CarryCart/` folder contents into the repository root, excluding `instance/`, database files, passwords, keys, and preview screenshots.

Runtime: Python 3.12, gunicorn, SQLite persisted on `/data`, demo disabled in production. Before launch, supply `APP_SECRET` through private Railway environment variables and create the owner account securely.
