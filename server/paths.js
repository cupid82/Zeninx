/**
 * Where the project root is, for modules that live one directory down.
 *
 * The runtime state — paper-account.json, qwen-memory.json, qwen-drawings.json,
 * brain-data/ — sits at the project root, and the Python brain reads the same
 * files from that same place. Before these modules moved into `server/` they
 * each resolved that state with `path.join(__dirname, …)`, which was correct
 * only for as long as they sat at the root themselves.
 *
 * Leaving those alone after the move would not have thrown: `paper.js` would
 * have quietly written `server/paper-account.json` while `python -m brain`
 * carried on reading the root copy, and the account would have forked in two
 * with no error anywhere. Hence one shared constant rather than fourteen
 * copies of `'..'`.
 */
const path = require('path');

/** The project root — one level up from `server/`. */
const ROOT = path.join(__dirname, '..');

module.exports = { ROOT };
