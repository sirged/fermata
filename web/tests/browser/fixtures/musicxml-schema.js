// Checks on editor output. noteOrderErrors (always) holds each <note>'s
// children to the 4.0 schema's sequence; schemaErrors validates against the XSD
// at FERMATA_MUSICXML_XSD via lxml, as the server tests do, or returns null.
import { execFileSync } from "node:child_process";
import fs from "node:fs";

// <note>'s content model, in order. Entries in one inner array share a slot
// (the schema's choice between a pitch, an unpitched note and a rest).
const NOTE_ORDER = [
  ["grace"],
  ["cue"],
  ["chord"],
  ["pitch", "unpitched", "rest"],
  ["duration"],
  ["tie"],
  ["instrument"],
  ["footnote"],
  ["level"],
  ["voice"],
  ["type"],
  ["dot"],
  ["accidental"],
  ["time-modification"],
  ["stem"],
  ["notehead"],
  ["notehead-text"],
  ["staff"],
  ["beam"],
  ["notations"],
  ["lyric"],
  ["play"],
  ["listen"],
];

export function noteOrderErrors(page, xml) {
  return page.evaluate(
    ({ xml, order }) => {
      const slot = new Map();
      order.forEach((tags, i) => tags.forEach((t) => slot.set(t, i)));
      const doc = new DOMParser().parseFromString(xml, "application/xml");
      const errors = [];
      for (const note of doc.getElementsByTagName("note")) {
        const tags = [...note.children].map((c) => c.tagName);
        let at = -1;
        for (const t of tags) {
          const s = slot.get(t);
          if (s == null) {
            errors.push(`${note.getAttribute("id")}: unexpected <${t}>`);
            break;
          }
          if (s < at) {
            errors.push(`${note.getAttribute("id")}: <${t}> out of order in ${tags.join(",")}`);
            break;
          }
          at = s;
        }
        if (!tags.some((t) => t === "pitch" || t === "unpitched" || t === "rest")) {
          errors.push(`${note.getAttribute("id")}: no pitch, unpitched or rest`);
        }
      }
      return errors;
    },
    { xml, order: NOTE_ORDER },
  );
}

const VALIDATE = `
import sys
from lxml import etree
schema = etree.XMLSchema(etree.parse(sys.argv[1]))
doc = etree.fromstring(sys.stdin.buffer.read())
schema.validate(doc)
print("\\n".join(f"line {e.line}: {e.message}" for e in schema.error_log))
`;

export function schemaErrors(xml) {
  const xsd = process.env.FERMATA_MUSICXML_XSD;
  if (!xsd || !fs.existsSync(xsd)) return null;
  // The same interpreter the test server runs on, which has lxml installed.
  const out = execFileSync("python", ["-I", "-c", VALIDATE, xsd], { input: xml, encoding: "utf8" });
  return out.trim() ? out.trim().split("\n") : [];
}
