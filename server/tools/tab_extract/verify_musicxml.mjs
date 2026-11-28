// Load .musicxml files (or directories of them) with the alphaTab importer the
// web player uses, to catch output that is schema-valid but read wrongly.
// Usage: node verify_musicxml.mjs <alphaTab.mjs> [--onsets] [--repeats] [--ties] <file-or-dir>...
// Prints one JSON line per file; exits 1 if any file didn't load.
import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

async function main() {
    const [alphaTabPath, ...rest] = process.argv.slice(2);
    const wantOnsets = rest.includes("--onsets");
    const wantRepeats = rest.includes("--repeats");
    const wantTies = rest.includes("--ties");
    const targets = rest.filter(
        (a) => a !== "--onsets" && a !== "--repeats" && a !== "--ties");
    if (!alphaTabPath || targets.length === 0) {
        console.error("usage: node verify_musicxml.mjs <alphaTab.mjs> [--onsets] <file-or-dir> [...]");
        process.exit(2);
    }

    const files = [];
    for (const target of targets) {
        const st = fs.statSync(target);
        if (st.isDirectory()) {
            for (const name of fs.readdirSync(target)) {
                if (name.endsWith(".musicxml") || name.endsWith(".xml")) {
                    files.push(path.join(target, name));
                }
            }
        } else {
            files.push(target);
        }
    }

    const mod = await import(pathToFileURL(path.resolve(alphaTabPath)).href);
    const { ScoreLoader } = mod.importer;
    const { Settings } = mod;

    let anyFailed = false;
    for (const file of files) {
        const result = { file: path.basename(file) };
        try {
            const bytes = new Uint8Array(fs.readFileSync(file));
            const score = ScoreLoader.loadScoreFromBytes(bytes, new Settings());
            let bars = 0, voices = 0, beats = 0, notes = 0, dottedBeats = 0;
            let firstNoteMidi = null, firstNoteString = null, firstNoteFret = null;
            let tuning = null;
            const onsets = [];
            const ties = [];
            for (const track of score.tracks) {
                for (const staff of track.staves) {
                    bars = Math.max(bars, staff.bars.length);
                    if (tuning === null && staff.tuning && staff.tuning.length) {
                        tuning = Array.from(staff.tuning);
                    }
                    for (const bar of staff.bars) {
                        for (const voice of bar.voices) {
                            // isEmpty marks alphaTab's filler voices, padded
                            // to the staff's busiest voice count.
                            if (voice.isEmpty) continue;
                            voices += 1;
                            for (const beat of voice.beats) {
                                beats += 1;
                                if (beat.dots > 0) dottedBeats += 1;
                                if (wantOnsets) {
                                    onsets.push([
                                        bar.index, voice.index,
                                        beat.playbackStart, beat.playbackDuration,
                                        beat.isRest,
                                    ]);
                                }
                                for (const note of beat.notes) {
                                    notes += 1;
                                    if (wantTies) {
                                        ties.push([
                                            bar.index, voice.index,
                                            note.string, note.fret,
                                            note.isTieOrigin, note.isTieDestination,
                                            note.harmonicType,
                                        ]);
                                    }
                                    // Mirrored against MusicXML: alphaTab numbers staff lines
                                    // from the bottom, MusicXML numbers strings from the top.
                                    if (firstNoteMidi === null) {
                                        firstNoteMidi = note.realValue;
                                        firstNoteString = note.string;
                                        firstNoteFret = note.fret;
                                    }
                                }
                            }
                        }
                    }
                }
            }
            Object.assign(result, {
                ok: true, bars, voices, beats, notes, dottedBeats,
                firstNoteMidi, firstNoteString, firstNoteFret, tuning,
            });
            if (wantOnsets) result.onsets = onsets;
            if (wantTies) {
                // alphaTab reads <tied> and ignores <tie>, so only the note-ons show
                // whether a tied note is re-struck (Rule 18).
                result.ties = ties;
                const midiFile = new mod.midi.MidiFile();
                const handler = new mod.midi.AlphaSynthMidiFileHandler(midiFile);
                const generator = new mod.midi.MidiFileGenerator(
                    score, new Settings(), handler);
                generator.generate();
                const noteOns = [];
                for (const event of midiFile.events) {
                    if (event.constructor.name === "NoteOnEvent") {
                        noteOns.push([event.tick, event.noteKey]);
                    }
                }
                result.noteOns = noteOns;
            }
            if (wantRepeats) {
                const repeats = score.masterBars.map((mb) => ({
                    isRepeatStart: mb.isRepeatStart,
                    isRepeatEnd: mb.isRepeatEnd,
                    repeatCount: mb.repeatCount,
                    alternateEndings: mb.alternateEndings, // bitmask: bit n-1 is ending n
                }));
                const midiFile = new mod.midi.MidiFile();
                const handler = new mod.midi.AlphaSynthMidiFileHandler(midiFile);
                const generator = new mod.midi.MidiFileGenerator(score, new Settings(), handler);
                generator.generate();
                // 1-based bar numbers in playback order (Rule 15).
                const tickLookup = generator.tickLookup.masterBars.map(
                    (item) => item.masterBar.index + 1);
                Object.assign(result, { repeats, tickLookup });
            }
        } catch (e) {
            anyFailed = true;
            Object.assign(result, { ok: false, error: String(e && e.stack ? e.stack : e) });
        }
        console.log(JSON.stringify(result));
    }
    if (anyFailed) process.exitCode = 1;
}

main();
