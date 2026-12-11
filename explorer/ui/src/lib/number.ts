// Locale-aware number input for user fields of type `number`. The backend takes plain decimal
// text (`1234.56`, the only form the contract and the Python ingest accept); this turns what a
// person types into that text, or says why not.
//
// Rules (D12: German is the working locale, so a lone comma is a decimal comma):
//   - blanks, no-break spaces, thin spaces and apostrophes are ignored ("1 234,5", "1'234.5")
//   - both "," and ".": the one that comes LAST is the decimal mark, the other must group by
//     three digits ("1.234,56" -> 1234.56, "1,234.56" -> 1234.56)
//   - only ",": decimal comma ("1234,5" -> 1234.5); more than one comma is an error
//   - only ".": decimal point ("1234.56", "0.5"), except
//       "1.234.567" (two or more groups of exactly three digits) = thousands separators, and
//       "1.234" (ONE group of exactly three digits after 1-3 digits) = ambiguous -> error, because
//       German "1.234" is 1234 and English "1.234" is 1.234. The message says how to write it.
//   - sign, optional exponent are NOT accepted (the field is for amounts, not for science)

export type NumberParse = { ok: true; text: string } | { ok: false; reason: string };

const GROUPS = /[\s  '’]/g;

export function parseNumberInput(raw: string): NumberParse {
  const input = raw.replace(GROUPS, "");
  if (input === "") return { ok: true, text: "" };
  const m = /^([+-]?)([0-9.,]+)$/.exec(input);
  if (!m) return { ok: false, reason: "Not a number. Use digits, for example 1234,56 or 1.234,56." };
  const sign = m[1] === "-" ? "-" : "";
  const body = m[2];
  const commas = (body.match(/,/g) ?? []).length;
  const dots = (body.match(/\./g) ?? []).length;
  const bad = { ok: false as const, reason: "Not a number. Use digits, for example 1234,56 or 1.234,56." };
  let integer: string;
  let fraction = "";

  if (commas > 0 && dots > 0) {
    const decimalIsComma = body.lastIndexOf(",") > body.lastIndexOf(".");
    const dec = decimalIsComma ? "," : ".";
    const group = decimalIsComma ? "." : ",";
    if ((body.match(new RegExp(`\\${dec}`, "g")) ?? []).length !== 1) return bad;
    const [head, tail] = body.split(dec);
    if (!new RegExp(`^[0-9]{1,3}(\\${group}[0-9]{3})+$`).test(head)) return bad;
    if (!/^[0-9]+$/.test(tail)) return bad;
    integer = head.split(group).join("");
    fraction = tail;
  } else if (commas > 0) {
    if (commas > 1) return bad;
    const [head, tail] = body.split(",");
    if (!/^[0-9]*$/.test(head) || !/^[0-9]*$/.test(tail) || (head === "" && tail === "")) return bad;
    integer = head || "0";
    fraction = tail;
  } else if (dots > 0) {
    if (dots >= 2) {
      if (!/^[0-9]{1,3}(\.[0-9]{3}){2,}$/.test(body)) return bad;
      integer = body.split(".").join("");
    } else {
      const [head, tail] = body.split(".");
      if (!/^[0-9]*$/.test(head) || !/^[0-9]*$/.test(tail) || (head === "" && tail === "")) return bad;
      if (/^[0-9]{1,3}$/.test(head) && /^[0-9]{3}$/.test(tail)) {
        return {
          ok: false,
          reason: `"${raw.trim()}" could mean ${head}${tail} or ${head}.${tail}. Write ${head}${tail} for the first, ${head},${tail} for the second.`,
        };
      }
      integer = head || "0";
      fraction = tail;
    }
  } else {
    integer = body;
  }
  integer = integer.replace(/^0+(?=[0-9])/, "");
  const text = `${sign}${integer}${fraction ? `.${fraction}` : ""}`;
  return { ok: true, text: text === "-0" ? "0" : text };
}

/** Plain decimal text from the backend for display in the user's locale ("1234.5" -> "1.234,5"). */
export function showNumber(text: string | null, locale?: string): string {
  if (text === null || text === "") return "";
  const n = Number(text);
  if (!Number.isFinite(n)) return text;
  return n.toLocaleString(locale, { maximumFractionDigits: 10 });
}
