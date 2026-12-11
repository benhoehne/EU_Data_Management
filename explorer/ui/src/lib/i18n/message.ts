// Message format of the dictionaries (a small subset of ICU, no dependency):
//   {name}                                       plain placeholder (the value as text)
//   {n, plural, =0 {none} one {# row} other {# rows}}   plural by the locale's rules; `#` = n in the locale's number format
// Branch texts may contain placeholders again. Everything else is literal text; there is no quoting
// because the messages need no literal braces.

export type Params = Record<string, string | number>;

interface Plural {
  name: string;
  branches: Map<string, string>;
}

/** Index of the `}` that closes the `{` at `open`. */
function close(text: string, open: number): number {
  let depth = 0;
  for (let i = open; i < text.length; i++) {
    if (text[i] === "{") depth++;
    else if (text[i] === "}" && --depth === 0) return i;
  }
  throw new Error(`unbalanced braces in message: ${text}`);
}

function parseArgument(inner: string): { name: string; plural?: Plural } {
  const comma = inner.indexOf(",");
  if (comma < 0) return { name: inner.trim() };
  const name = inner.slice(0, comma).trim();
  const rest = inner.slice(comma + 1).trimStart();
  if (!rest.startsWith("plural,")) throw new Error(`unsupported argument type in {${inner}}`);
  let body = rest.slice("plural,".length);
  const branches = new Map<string, string>();
  for (;;) {
    body = body.trimStart();
    if (!body) break;
    const open = body.indexOf("{");
    if (open < 0) throw new Error(`plural branch without text in {${inner}}`);
    const category = body.slice(0, open).trim();
    const end = close(body, open);
    branches.set(category, body.slice(open + 1, end));
    body = body.slice(end + 1);
  }
  if (!branches.has("other")) throw new Error(`plural without "other" in {${inner}}`);
  return { name, plural: { name, branches } };
}

const numberFormats = new Map<string, Intl.NumberFormat>();
function numberFormat(locale: string): Intl.NumberFormat {
  let f = numberFormats.get(locale);
  if (!f) numberFormats.set(locale, (f = new Intl.NumberFormat(locale)));
  return f;
}
const pluralRules = new Map<string, Intl.PluralRules>();
function rules(locale: string): Intl.PluralRules {
  let r = pluralRules.get(locale);
  if (!r) pluralRules.set(locale, (r = new Intl.PluralRules(locale)));
  return r;
}

/** Fills the placeholders of `message`. A missing parameter is left visible as `{name}` (a test forbids it). */
export function formatMessage(message: string, params: Params | undefined, locale: string): string {
  let out = "";
  let i = 0;
  while (i < message.length) {
    const open = message.indexOf("{", i);
    if (open < 0) {
      out += message.slice(i);
      break;
    }
    out += message.slice(i, open);
    const end = close(message, open);
    const { name, plural } = parseArgument(message.slice(open + 1, end));
    const value = params?.[name];
    if (value === undefined) {
      out += `{${name}}`;
    } else if (plural) {
      const n = Number(value);
      const branch =
        plural.branches.get(`=${n}`) ?? plural.branches.get(rules(locale).select(n)) ?? plural.branches.get("other")!;
      out += formatMessage(branch.replaceAll("#", numberFormat(locale).format(n)), params, locale);
    } else {
      out += String(value);
    }
    i = end + 1;
  }
  return out;
}

/** The names a message needs (plain and plural arguments, also inside plural branches). */
export function placeholders(message: string): Set<string> {
  const names = new Set<string>();
  let i = 0;
  while (i < message.length) {
    const open = message.indexOf("{", i);
    if (open < 0) break;
    const end = close(message, open);
    const { name, plural } = parseArgument(message.slice(open + 1, end));
    names.add(name);
    if (plural) for (const branch of plural.branches.values()) for (const n of placeholders(branch)) names.add(n);
    i = end + 1;
  }
  return names;
}

/** Plural categories used by a message (for the "has the branches the language needs" test). */
export function pluralCategories(message: string): Set<string>[] {
  const found: Set<string>[] = [];
  let i = 0;
  while (i < message.length) {
    const open = message.indexOf("{", i);
    if (open < 0) break;
    const end = close(message, open);
    const { plural } = parseArgument(message.slice(open + 1, end));
    if (plural) found.push(new Set(plural.branches.keys()));
    i = end + 1;
  }
  return found;
}
