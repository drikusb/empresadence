---
description: For people who change the Empresadence code. How the app fits together, how to add a feature, how to test it, the extension points and how to add a migration.
---

# Developers

These pages are for people who change the code. You need to know some Python and Django. To run the app first, see [Install for development](../hosting/install-for-development.md).

Every example uses the Harbour Lights demo data from `docs/_tools/seed_demo.py`. Load it into your development copy and you can follow each example in the browser.

- [How the app fits together](how-the-app-fits-together.md): the apps, the code names, and how a request finds its organisation and team
- [Add a feature, start to finish](add-a-feature.md): a worked example from model to docs page
- [Testing](testing.md): how to run the tests, the isolation tests and the accessibility check
- [Extension points](extension-points.md): what a deployment can add without changing the code
- [Migrations for contributors](migrations.md): numbering, data migrations and what to say in a pull request

`CONTRIBUTING.md` at the top of the repository has the code style, branch names and commit messages. `AGENTS.md` has the same rules for AI agents.

```{toctree}
:hidden:

how-the-app-fits-together
add-a-feature
testing
extension-points
migrations
```
