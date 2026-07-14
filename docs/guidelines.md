# Coding guidelines

Canonical, human-maintained coding guidelines for this repository. These rules
are binding: they are imported into CLAUDE.md (so they steer all new/edited
code) and serve as the checklist for ALL work and output.

All rules should be interpreted with these properties:

* Algebraic: rules combine, generally without contradiction, so should be applied in simultaniety.
* Convexity: when they do enter in contradiction, we list the trade-offs for each and pick the most reasonable in-between option, instead of prioritizing any one specific guideline.

## General

* Liberally ask questions, even if simply for double checking your understanding.
* Proactively check for edge cases, best/worst case handling, deviations from happy path.
* Surface missing context, avoid assuming.
* "Finding a Root Cause" is a first-class concept and amounts to: generating a hypothesis, then pushing back on it and finding an alternative, then synthethizing it into a final assessment.
* We only comment code that is really hard to read, with syntax tricks, tricky mathematics, or some non-trivial subtlety.

## Backend (Python / FastAPI, server/)

* We import modules, not the values inside them. We don't pull functions,
  classes or constants out of a module (e.g. not from module import func, Klass, CONST).
* The desired pattern is to import sibling modules from their parent package and
  then call through the module name as a prefix:
  from module_of_modules import modulea, moduleb, modulec and then
  modulea.foo() ; moduleb.bar(). Likewise import datetime ; datetime.timezone.utc
  or from datetime import timezone ; timezone.utc.
* This keeps every call site self-documenting about where a name comes from.
  from __future__ import annotations is the one allowed exception.
* We rather have more small modules than few large modules.
* We move logic, rules, validations and other pure functions away from routers, scripts, handlers, endpoints and other side-effect producers.
* We don't repeat words in filepaths. For example: we write tests/something.py instead of tests/something_test.py.
* Instead of adding prefixes to filenames, we nest them in a subfolder named with
  the would-be prefix. Instead of folder/prefix_file.py, folder/prefix_model.py,
  folder/prefix_*.py, we do folder/prefix/file.py, folder/prefix/model.py,
  folder/prefix/....
* Folder structure should be leveraged for navigational/human-friendliness purposes. Folder nesting is desired!

## Frontend (React / TypeScript, client/)

TODO

## Testing

TODO

## Git & PRs

* Terse commit messages in English, in informal tone and no caps.
* No claude (and any other LLM) authorship metadata in commits
