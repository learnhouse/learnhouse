// Islands (<lh-island>) and slots (<lh-slot>) are display: contents wrappers
// around server-rendered markup (src/lh/islands). Sibling selectors such as
// `.month + .month` stop matching when one of the two elements sits inside a
// wrapper. For rules whose selector is two simple compounds joined by `+` or
// `~`, this adds versions that look through the wrappers:
//
//   .a + W > .b:first-child                 (b wrapped)
//   W:has(> .a:last-child) + .b             (a wrapped)
//   W:has(> .a:last-child) + W > .b:first-child
const W = ':is(lh-island, lh-slot)';
const SIMPLE = '[^\\s>+~,()]+';
const PAIR = new RegExp(`^(${SIMPLE})\\s*([+~])\\s*(${SIMPLE})$`);

module.exports = () => ({
  postcssPlugin: 'lh-islands-siblings',
  Rule(rule) {
    if (rule.__lhDone || !/[+~]/.test(rule.selector)) return;
    rule.__lhDone = true;
    const extra = [];
    for (const sel of rule.selectors) {
      const m = sel.trim().match(PAIR);
      if (!m) continue;
      const [, a, op, b] = m;
      // The `~` of an attribute selector ([class~='x']) is not a combinator.
      const balanced = (s) => (s.match(/\[/g) || []).length === (s.match(/\]/g) || []).length;
      if (!balanced(a) || !balanced(b)) continue;
      extra.push(
        `${a} ${op} ${W} > ${b}:first-child`,
        `${W}:has(> ${a}:last-child) ${op} ${b}`,
        `${W}:has(> ${a}:last-child) ${op} ${W} > ${b}:first-child`,
      );
    }
    if (extra.length) rule.selectors = [...rule.selectors, ...extra];
  },
});
module.exports.postcss = true;
