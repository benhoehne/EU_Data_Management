/** Same rule as the contract (`field_definitions.key`): a letter, then letters, digits, underscore; 64 at most. */
export const KEY_PATTERN = /^[a-z][a-z0-9_]{0,63}$/;

/** A key from a label: "Fördersumme (€)" -> "foerdersumme". Umlauts and ß are spelled out, other accents dropped. */
export function keyFromLabel(label: string): string {
  const spelled = label
    .trim()
    .toLowerCase()
    .replace(/ä/g, "ae")
    .replace(/ö/g, "oe")
    .replace(/ü/g, "ue")
    .replace(/ß/g, "ss")
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "");
  let key = spelled.replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "");
  if (key && !/^[a-z]/.test(key)) key = `f_${key}`;
  return key.slice(0, 64).replace(/_+$/, "");
}
