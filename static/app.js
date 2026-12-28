// Oberfläche des Etikettendruckers. Gezeichnet wird auf dem Server, die Seite zeigt genau die Druckpunkte.

// Werkzeug ------------------------------------------------------------------

const $ = (suche, wo = document) => wo.querySelector(suche);

function el(name, eigenschaften = {}, ...kinder) {
  const knoten = document.createElement(name);
  for (const [k, v] of Object.entries(eigenschaften)) {
    if (v === undefined || v === null || v === false) continue;
    if (k.startsWith('on')) knoten.addEventListener(k.slice(2), v);
    else if (k === 'style') knoten.style.cssText = v;
    else if (k in knoten && !['list', 'form', 'type', 'role'].includes(k)) knoten[k] = v;
    else knoten.setAttribute(k, v === true ? '' : v);
  }
  knoten.append(...kinder.flat().filter(k => k !== null && k !== undefined && k !== false));
  return knoten;
}

async function api(weg, daten, methode = daten === undefined ? 'GET' : 'POST') {
  let antwort;
  try {
    antwort = await fetch(weg, { method: methode, headers: { 'Content-Type': 'application/json' }, body: daten === undefined ? undefined : JSON.stringify(daten) });
  } catch {
    throw Object.assign(new Error('Der Server antwortet nicht. Starte den Etikettendrucker im Anwendungsmenü neu.'), { netz: true });
  }
  const inhalt = await antwort.json().catch(() => ({ fehler: `Der Server meldet Fehler ${antwort.status}.` }));
  if (!antwort.ok) throw new Error(inhalt.fehler || `Der Server meldet Fehler ${antwort.status}.`);
  return inhalt;
}

let meldungsUhr;
function melde(text) {
  const kasten = $('#meldung');
  kasten.textContent = text;
  kasten.hidePopover();
  kasten.showPopover(); // neu aufgeklappt liegt sie auch über einem offenen Dialog
  clearTimeout(meldungsUhr);
  meldungsUhr = setTimeout(() => kasten.hidePopover(), 5000);
}

const versuche = tu => async (...werte) => { try { return await tu(...werte); } catch (fehler) { melde(fehler.message); } };
const zahl = (wert, stellen = 0) => wert.toLocaleString('de-DE', { maximumFractionDigits: stellen });

function umschalter(knoten, wert, beiWechsel) {
  for (const knopf of knoten.querySelectorAll('button')) {
    knopf.setAttribute('aria-pressed', knopf.dataset.wert === String(wert));
    if (beiWechsel) knopf.onclick = () => { umschalter(knoten, knopf.dataset.wert); beiWechsel(knopf.dataset.wert); };
  }
}

function neuerUmschalter(wahl, wert, beiWechsel, name) {
  const knoten = el('div', { className: 'umschalter', role: 'group', 'aria-label': name },
    wahl.map(([w, text]) => el('button', { type: 'button', 'data-wert': w }, text)));
  umschalter(knoten, wert, beiWechsel);
  return knoten;
}

// Zustand -------------------------------------------------------------------

const ZEILE = { text: '', anteil: 1, fett: true, kursiv: false, unterstrichen: false };
const NEUER = {
  text: () => ({ art: 'text', zeilen: [{ ...ZEILE }], schrift: 'Noto Sans', breite: 1, groesse: null, ausrichtung: 'mitte' }),
  symbol: () => ({ art: 'symbol', zeichen: '⭐', groesse: 1, variante: 0 }),
  qr: () => ({ art: 'qr', inhalt: 'https://' }),
  strichcode: () => ({ art: 'strichcode', inhalt: 'KISTE-001', typ: 'code128', strich: 3, beschriftung: true }),
  bild: () => ({ art: 'bild', daten: '', modus: 'schwelle', schwelle: 50, groesse: 1, umkehren: false }),
  linie: () => ({ art: 'linie' }),
  abstand: () => ({ art: 'abstand', mm: 3 }),
};
const NAMEN = { text: 'Text', symbol: 'Symbol', qr: 'QR-Code', strichcode: 'Strichcode', bild: 'Bild', linie: 'Linie', abstand: 'Abstand' };
const leeresEtikett = () => ({ bausteine: [NEUER.text()], rahmen: 'ohne', negativ: false, abstand_mm: 1.5, laenge_mm: null, ausrichtung: 'mitte', kopien: 1 });
const BEISPIELE = {
  Kiste: { text: 'Werkstatt', untertitel: 'Schublade 3', symbol: '🔧', rahmen: 'rund' },
  Kabel: { text: ['USB-C', { text: '2 m, 100 W', anteil: 0.7, fett: false }], symbol: '🔌' },
  Sicherung: { rahmen: 'eckig', bausteine: [{ art: 'text', text: 'F12' }, { art: 'linie' }, { art: 'text', ausrichtung: 'links', zeilen: [{ text: 'Herd' }, { text: '3 x 16 A, RCD 2', fett: false }] }] },
  Gewürz: { text: 'Paprika', schrift: 'Comfortaa', symbol: '🌶', rahmen: 'balken' },
  Warnung: { text: 'Vorsicht\nheiß', symbol: '🔥', negativ: true, rahmen: 'rund' },
  Wegweiser: { text: 'Keller', negativ: true, rahmen: 'schild' },
  Inventar: { text: '{Name}', untertitel: '{Raum}', strichcode: 'INV-{nr:4}' },
  'Mit QR-Code': { text: 'Anleitung', untertitel: 'Scan mich', qr: 'https://example.org' },
};

let grund;            // Schriften, Symbole und Maße vom Server
let z = {             // alles, was auf der Seite eingestellt ist
  etikett: leeresEtikett(), gewaehlt: 0, modus: 'eins', liste: '', kopien: 1,
  art: { eins: 'streifen', liste: 'streifen' }, marken: { einzeln: 'ohne', streifen: 'linie' }, rand_mm: 2.5, gleich: true,
};

function geaendert({ neuBauen = false } = {}) {
  try { localStorage.setItem('etikettendrucker', JSON.stringify(z)); } catch { /* ein großes Bild passt nicht in den Speicher, dann eben nicht */ }
  if (neuBauen) zeigeEditor();
  else zeigeReihe();
  planeVorschau();
}

async function lade(etikett, { modus = 'eins', liste = z.liste } = {}) {
  const voll = await api('/api/ausschreiben', etikett);
  Object.assign(z, { etikett: { ...voll, kopien: 1 }, kopien: modus === 'eins' ? voll.kopien : 1, gewaehlt: Math.max(0, voll.bausteine.findIndex(b => b.art === 'text')), modus, liste });
  zeigeAlles();
}

// Editor --------------------------------------------------------------------

const texte = () => z.etikett.bausteine.flatMap(b => (b.art === 'text' ? b.zeilen.map(t => t.text) : b.art === 'qr' || b.art === 'strichcode' ? [b.inhalt] : []));
const REIHE = /\{(\d{1,6}|[a-z])\.\.(\d{1,6}|[a-z])\}/i;
const viele = () => z.modus === 'liste' || z.kopien > 1 || texte().some(t => REIHE.test(t));
const baustein = () => z.etikett.bausteine[z.gewaehlt];

const glyphe = (zeichen, variante = 0) => el('img', { className: 'glyphe', alt: zeichen, loading: 'lazy', src: `/api/symbol.png?zeichen=${encodeURIComponent(zeichen)}&variante=${variante}` });

function beschriftung(b) {
  if (b.art === 'text') return b.zeilen.map(t => t.text.trim()).filter(Boolean).join(' / ') || 'Text';
  if (b.art === 'symbol') return glyphe(b.zeichen, b.variante);
  return NAMEN[b.art];
}

function zeigeReihe() {
  $('#bausteine').replaceChildren(...z.etikett.bausteine.map((b, n) => el('button', {
    className: 'stein', role: 'tab', 'aria-selected': String(n === z.gewaehlt), title: NAMEN[b.art],
    onclick: () => { z.gewaehlt = n; zeigeEditor(); },
  }, el('span', {}, beschriftung(b)))));
}

function zeigeEditor() {
  const b = baustein();
  zeigeReihe();
  const dazu = el('div', { className: 'reihe' }, el('span', { className: 'hinweis dazu' }, 'Dazu:'),
    Object.keys(NEUER).map(art => el('button', { className: 'knopf klein', onclick: () => fuegeEin(art) }, NAMEN[art])));
  if (!b) return $('#eigenschaften').replaceChildren(dazu);
  const letzter = z.etikett.bausteine.length - 1;
  $('#eigenschaften').replaceChildren(dazu,
    el('div', { className: 'eigenkopf' }, el('h3', {}, NAMEN[b.art]), el('div', { className: 'knopfreihe' },
      el('button', { className: 'knopf klein', disabled: z.gewaehlt === 0, onclick: () => schiebe(-1) }, '← Nach links'),
      el('button', { className: 'knopf klein', disabled: z.gewaehlt === letzter, onclick: () => schiebe(1) }, 'Nach rechts →'),
      el('button', { className: 'knopf klein', onclick: entferne }, 'Entfernen'))),
    ...(EIGENSCHAFTEN[b.art]?.(b) ?? []));
}

function fuegeEin(art) {
  z.etikett.bausteine.splice(z.gewaehlt + 1, 0, NEUER[art]());
  z.gewaehlt = Math.min(z.gewaehlt + 1, z.etikett.bausteine.length - 1);
  geaendert({ neuBauen: true });
  $('#eigenschaften input:not([type=range]), #eigenschaften textarea')?.focus();
}

function schiebe(um) {
  const reihe = z.etikett.bausteine;
  [reihe[z.gewaehlt], reihe[z.gewaehlt + um]] = [reihe[z.gewaehlt + um], reihe[z.gewaehlt]];
  z.gewaehlt += um;
  geaendert({ neuBauen: true });
}

function entferne() {
  z.etikett.bausteine.splice(z.gewaehlt, 1);
  z.gewaehlt = Math.max(0, z.gewaehlt - 1);
  geaendert({ neuBauen: true });
}

function regler(name, wert, von, bis, schritt, einheit, tu) {
  const anzeige = el('output', {}, `${zahl(wert, 1)} ${einheit}`);
  return el('label', { className: 'regler' }, el('span', {}, name, anzeige), el('input', {
    type: 'range', min: von, max: bis, step: schritt, value: wert,
    oninput: e => { anzeige.textContent = `${zahl(+e.target.value, 1)} ${einheit}`; tu(+e.target.value); geaendert(); },
  }));
}

function haken(name, wert, tu) {
  return el('label', { className: 'haken' }, el('input', { type: 'checkbox', checked: wert, onchange: e => { tu(e.target.checked); geaendert(); } }), name);
}

function schriftwahl(b) {
  const alle = grund.schriften.includes(b.schrift) ? grund.schriften : [b.schrift, ...grund.schriften];
  return el('label', {}, 'Schrift', el('select', {
    style: `font-family:"${b.schrift}"`,
    onchange: e => { b.schrift = e.target.value; e.target.style.fontFamily = `"${b.schrift}"`; geaendert(); },
  }, alle.map(s => el('option', { value: s, selected: s === b.schrift, style: `font-family:"${s}"` }, s))));
}

const EIGENSCHAFTEN = {
  text(b) {
    const zeile = (t, n) => el('div', { className: 'textzeile' },
      el('input', {
        type: 'text', value: t.text, placeholder: n ? 'Weitere Zeile' : 'Was soll draufstehen?', maxLength: 400, autocomplete: 'off', 'aria-label': `Textzeile ${n + 1}`,
        oninput: e => { t.text = e.target.value; geaendert(); },
        onkeydown: e => { if (e.key === 'Enter' && !e.ctrlKey && !e.metaKey) { e.preventDefault(); neueZeile(b, n); } },
      }),
      el('div', { className: 'umschalter', role: 'group', 'aria-label': 'Stil' },
        [['fett', 'F', 'Fett'], ['kursiv', 'K', 'Kursiv'], ['unterstrichen', 'U', 'Unterstrichen']].map(([feld, kurz, name]) => el('button', {
          type: 'button', title: name, 'aria-label': name, className: `stil-${kurz.toLowerCase()}`, 'aria-pressed': String(t[feld]),
          onclick: e => { t[feld] = !t[feld]; e.currentTarget.setAttribute('aria-pressed', t[feld]); geaendert(); },
        }, kurz))),
      neuerUmschalter([['0.62', 'klein'], ['1', 'mittel'], ['1.5', 'groß']], t.anteil, w => { t.anteil = +w; geaendert(); }, 'Größe der Zeile'),
      el('button', { className: 'weg', title: 'Zeile entfernen', 'aria-label': 'Zeile entfernen', disabled: b.zeilen.length === 1, onclick: () => { b.zeilen.splice(n, 1); geaendert({ neuBauen: true }); } }, '✕'));
    return [
      ...b.zeilen.map(zeile),
      el('div', {}, el('button', { className: 'knopf klein', disabled: b.zeilen.length >= 6, onclick: () => neueZeile(b, b.zeilen.length - 1) }, 'Zeile dazu (Enter)')),
      el('div', { className: 'gitter' },
        schriftwahl(b),
        el('div', { className: 'feld' }, el('span', { className: 'feldname' }, 'Zeilen stehen'),
          neuerUmschalter([['links', 'Links'], ['mitte', 'Mitte'], ['rechts', 'Rechts']], b.ausrichtung, w => { b.ausrichtung = w; geaendert(); }, 'Zeilen stehen')),
        regler('Größe', (b.groesse ?? 1) * 100, 40, 100, 5, '%', w => { b.groesse = w >= 100 ? null : w / 100; }),
        regler('Breite der Buchstaben', b.breite * 100, 60, 160, 5, '%', w => { b.breite = w / 100; })),
    ];
  },
  symbol(b) {
    const wahl = el('div', { className: 'symbolwahl' });
    const knopf = s => el('button', {
      type: 'button', title: s.name, 'aria-label': s.name, 'data-zeichen': s.zeichen, 'aria-pressed': String(s.zeichen === b.zeichen),
      onclick: () => { b.zeichen = s.zeichen; b.variante = 0; wahl.querySelectorAll('button').forEach(k => k.setAttribute('aria-pressed', k.dataset.zeichen === s.zeichen)); geaendert(); },
    }, glyphe(s.zeichen));
    const alle = () => wahl.replaceChildren(...grund.symbole.map(g => el('section', {}, el('h3', {}, g.gruppe), el('div', {}, g.symbole.map(knopf)))));
    alle();
    let nummer = 0;
    const suche = async e => {
      const text = e.target.value.trim(), nr = ++nummer;
      if (!text) return alle();
      const treffer = await api(`/api/symbole?suche=${encodeURIComponent(text)}`);
      if (nr === nummer) wahl.replaceChildren(treffer.length ? el('div', {}, treffer.map(knopf)) : el('p', { className: 'leer' }, 'Dazu gibt es kein Symbol. Versuch ein anderes Wort.'));
    };
    return [
      el('input', { type: 'search', placeholder: 'Symbol suchen, zum Beispiel Müll, Strom oder Katze', 'aria-label': 'Symbol suchen', oninput: versuche(suche) }),
      wahl,
      el('div', { className: 'gitter' }, regler('Größe', b.groesse * 100, 40, 100, 5, '%', w => { b.groesse = w / 100; }),
        el('div', {}, el('button', { className: 'knopf klein', onclick: () => { b.variante = (b.variante + 1) % 4; geaendert(); } }, 'Andere Zeichnung probieren'))),
    ];
  },
  qr(b) {
    return [
      el('label', {}, 'Inhalt, höchstens etwa 50 Zeichen', el('input', { type: 'text', value: b.inhalt, autocomplete: 'off', spellcheck: false, oninput: e => { b.inhalt = e.target.value; geaendert(); } })),
      el('p', { className: 'hinweis' }, 'Der Code wird höchstens 4,6 mm groß, dein Handy liest ihn trotzdem. Halt es etwa 10 cm darüber.'),
    ];
  },
  strichcode(b) {
    return [el('div', { className: 'gitter' },
      el('label', {}, 'Inhalt', el('input', { type: 'text', value: b.inhalt, autocomplete: 'off', spellcheck: false, oninput: e => { b.inhalt = e.target.value; geaendert(); } })),
      el('div', { className: 'feld' }, el('span', { className: 'feldname' }, 'Art'), neuerUmschalter([['code128', 'Code 128'], ['ean', 'EAN']], b.typ, w => { b.typ = w; geaendert(); }, 'Art')),
      regler('Strichstärke', b.strich, 2, 6, 1, 'Punkte', w => { b.strich = w; }),
      haken('Inhalt darunter schreiben', b.beschriftung, w => { b.beschriftung = w; }))];
  },
  bild(b) {
    const wahl = el('input', { type: 'file', accept: 'image/*', hidden: true, onchange: versuche(async e => { if (e.target.files[0]) { b.daten = await ladeBild(e.target.files[0]); geaendert(); } }) });
    return [wahl,
      el('div', { className: 'knopfreihe mitte' }, el('button', { className: 'knopf', onclick: () => wahl.click() }, 'Bild wählen'),
        el('span', { className: 'hinweis' }, 'oder hierher ziehen oder einfügen. Einfache Motive mit klaren Kanten werden am besten.')),
      el('div', { className: 'gitter' },
        el('div', { className: 'feld' }, el('span', { className: 'feldname' }, 'Umwandlung'), neuerUmschalter([['schwelle', 'Klare Kanten'], ['raster', 'Foto gerastert']], b.modus, w => { b.modus = w; geaendert(); }, 'Umwandlung')),
        regler('Schwarz ab', b.schwelle, 5, 95, 5, '%', w => { b.schwelle = w; }),
        regler('Größe', b.groesse * 100, 40, 100, 5, '%', w => { b.groesse = w / 100; }),
        haken('Farben umkehren', b.umkehren, w => { b.umkehren = w; }))];
  },
  abstand: b => [regler('Leerraum', b.mm, 0.5, 40, 0.5, 'mm', w => { b.mm = w; })],
  linie: () => [el('p', { className: 'hinweis' }, 'Eine senkrechte Trennlinie über die ganze Höhe.')],
};

function neueZeile(b, nach) {
  if (b.zeilen.length >= 6) return;
  b.zeilen.splice(nach + 1, 0, { ...ZEILE, fett: b.zeilen[nach].fett });
  geaendert({ neuBauen: true });
  document.querySelectorAll('.textzeile input')[nach + 1]?.focus();
}

// Der Drucker hat 30 Zeilen, mehr als 240 Bildzeilen bringen nichts
async function ladeBild(datei) {
  const adresse = URL.createObjectURL(datei);
  try {
    const bild = new Image();
    bild.src = adresse;
    await bild.decode().catch(() => { throw new Error('Diese Datei lässt sich nicht als Bild öffnen.'); });
    const b = bild.naturalWidth || 600, h = bild.naturalHeight || 240, faktor = Math.min(1, 240 / h, 3000 / b);
    const flaeche = el('canvas', { width: Math.max(1, Math.round(b * faktor)), height: Math.max(1, Math.round(h * faktor)) });
    flaeche.getContext('2d').drawImage(bild, 0, 0, flaeche.width, flaeche.height);
    return flaeche.toDataURL('image/png');
  } finally {
    URL.revokeObjectURL(adresse);
  }
}

async function nimmBild(datei) {
  const daten = await ladeBild(datei);
  if (baustein()?.art !== 'bild') fuegeEin('bild');
  baustein().daten = daten;
  geaendert({ neuBauen: true });
}

// Form und Druck --------------------------------------------------------------

const RAHMEN = {
  ohne: ['Ohne', ''], eckig: ['Eckig', '<path d="M2 2h42v16H2z"/>'], rund: ['Rund', '<rect x="2" y="2" width="42" height="16" rx="5"/>'],
  dick: ['Dick', '<path stroke-width="3.4" d="M3 3h40v14H3z"/>'], doppelt: ['Doppelt', '<path d="M1.5 1.5h43v17h-43zM5 5h36v10H5z"/>'],
  gestrichelt: ['Gestrichelt', '<path stroke-dasharray="4 3" d="M2 2h42v16H2z"/>'], balken: ['Balken', '<path d="M2 2h42M2 18h42"/>'],
  schild: ['Schild', '<path d="M2 2h33l9 8-9 8H2z"/>'],
};

// Beim Umschalten auf eine feste Länge mit der jetzigen anfangen, auf 5 mm aufgerundet
const vorschlagLaenge = () => Math.min(640, Math.ceil(Math.max(...(letzteVorschau?.etiketten.map(e => e.laenge_mm) ?? [60])) / 5) * 5);

function zeigeForm() {
  const e = z.etikett;
  $('#rahmen').replaceChildren(...Object.entries(RAHMEN).map(([wert, [name, bild]]) => {
    const knopf = el('button', { type: 'button', role: 'radio', 'aria-checked': String(e.rahmen === wert), onclick: () => { e.rahmen = wert; zeigeForm(); geaendert(); } });
    knopf.innerHTML = `<svg viewBox="0 0 46 20" aria-hidden="true">${bild}</svg>${name}`;
    return knopf;
  }));
  $('#negativ').checked = e.negativ;
  umschalter($('#laenge-art'), e.laenge_mm === null ? 'auto' : 'fest', w => { e.laenge_mm = w === 'fest' ? vorschlagLaenge() : null; zeigeForm(); geaendert(); });
  $('#laenge-feld').hidden = $('#ausrichtung-feld').hidden = e.laenge_mm === null;
  $('#laenge').value = e.laenge_mm ?? '';
  umschalter($('#ausrichtung'), e.ausrichtung, w => { e.ausrichtung = w; geaendert(); });
}

// Platzhalter, die aus einer Liste kommen müssen. {nr}, {datum} und Reihen füllt der Server selbst
const platzhalter = () => [...new Set(texte().flatMap(t => t.match(/\{[^{}]{1,60}\}/g) ?? []))].filter(p => !/^\{(nr(:\d)?|datum)\}$/i.test(p) && !REIHE.test(p));

// Ein Feld, in dem gerade jemand tippt, bleibt in Ruhe
function setzeFeld(feld, wert) {
  if (document.activeElement !== $(feld)) $(feld).value = wert;
}

function zeigeDruck() {
  const liste = z.modus === 'liste', art = z.art[z.modus];
  umschalter($('#modus'), z.modus, w => { z.modus = w; zeigeDruck(); geaendert(); });
  $('#liste-feld').hidden = !liste;
  $('#kopien-feld').hidden = liste;
  setzeFeld('#kopien', z.kopien);
  if ($('#liste').value !== z.liste) $('#liste').value = z.liste;
  $('#art-feld').hidden = !viele();
  umschalter($('#art'), art, w => { z.art[z.modus] = w; zeigeDruck(); geaendert(); });
  $('#art-hinweis').textContent = art === 'streifen'
    ? 'Alle am Stück mit Schnittmarken, danach mit der Schere trennen. Spart je Etikett rund 1 cm Band.'
    : 'Der Drucker wartet nach jedem Etikett, bis du es am Gerät abgeschnitten hast. Kostet je Etikett rund 1 cm Band mehr.';
  const wieGedruckt = viele() ? art : 'einzeln';
  umschalter($('#marken'), z.marken[wieGedruckt], w => { z.marken[wieGedruckt] = w; geaendert(); });
  setzeFeld('#rand', z.rand_mm);
  $('#gleich').checked = z.gleich;
  $('#gleich-feld').hidden = !liste;
  zeigeListenhinweis();
}

function zeigeListenhinweis() {
  const namen = platzhalter();
  $('#liste-hinweis').textContent = namen.length
    ? `Dein Etikett hat Platzhalter: ${namen.join(', ')}. Die erste Zeile der Tabelle nennt die Spalten, eine Spalte Anzahl bestimmt die Kopien.`
    : 'Jede Zeile ersetzt den Text im Etikett. | beginnt eine neue Zeile, {1..12} zählt durch, {Name} im Etikett holt die Spalte Name.';
}

function anfrage() {
  const art = viele() ? z.art[z.modus] : 'einzeln';
  const druck = { art, marken: z.marken[art], rand_mm: z.rand_mm };
  if (z.modus === 'liste') return { liste: { vorlage: z.etikett, text: z.liste }, gleich: z.gleich, ...druck };
  return { etiketten: [{ ...z.etikett, kopien: z.kopien }], ...druck };
}

// Vorschau auf der Schneidematte -------------------------------------------------

const BANDFARBEN = { weiß: '#fdfcf8', transparent: 'rgba(225,238,248,.86)', gelb: '#ffd21f', rot: '#d8392f', grün: '#35a45a', blau: '#3a7bd5', silber: 'linear-gradient(100deg,#d9dde2,#b9bfc7 45%,#e6e9ed)' };

function bandstueck(bild, spalten, { vorlauf = 0, schnitt = false } = {}) {
  const m = grund.masse, laenge = spalten / m.spalten_je_mm + 2 * vorlauf;
  const mm = wert => `calc(var(--mm) * ${wert}px)`;
  return el('div', { className: `band${schnitt ? ' schnitt' : ''}`, style: `--laenge:${laenge}` },
    vorlauf ? el('i', { className: 'leerlauf', style: `left:0;width:${mm(vorlauf)}` }) : null,
    vorlauf ? el('i', { className: 'leerlauf', style: `right:0;width:${mm(vorlauf)}` }) : null,
    bild ? el('img', { src: bild, alt: '', style: `left:${mm(vorlauf)};top:${mm(m.oben_mm)};width:${mm(spalten / m.spalten_je_mm)};height:${mm(m.druck_mm)}` }) : null);
}

let vorschauUhr, unterwegs = false, veraltet = false, vorschauOffen = false, letzteVorschau = null;
function planeVorschau() {
  clearTimeout(vorschauUhr);
  vorschauUhr = setTimeout(vorschau, 90);
}

const istLeer = () => z.etikett.bausteine.every(b => b.art === 'text' && b.zeilen.every(t => !t.text.trim()));

// Immer nur eine Anfrage zugleich, sonst stauen sie sich bei langen Listen
async function vorschau() {
  if (unterwegs) { veraltet = true; return; }
  unterwegs = true;
  zeigeDruck();
  try {
    if (z.modus === 'liste' && !z.liste.trim()) stoere('Trag rechts die Liste ein, dann erscheinen hier alle Etiketten.', true);
    else if (z.modus === 'eins' && istLeer()) stoere('Noch ist das Etikett leer. Schreib unten, was draufstehen soll.', true);
    else zeigeVorschau(await api('/api/vorschau', anfrage()));
  } catch (fehler) {
    stoere(fehler.message);
    vorschauOffen = fehler.netz;
  } finally {
    unterwegs = false;
    if (veraltet) { veraltet = false; vorschau(); }
  }
}

function zeigeVorschau(daten) {
  letzteVorschau = daten;
  $('#matte').classList.remove('stoerung');
  zeichneMatte(daten);
  $('#drucken').textContent = daten.anzahl === 1 ? 'Drucken' : `${daten.anzahl} Etiketten drucken`;
  $('#drucken').disabled = false;
  const zeit = daten.dauer < 100 ? `${daten.dauer} Sekunden` : `${Math.round(daten.dauer / 60)} Minuten`;
  const knapp = daten.band_mm > daten.rest_mm;
  $('#bilanz').textContent = `Braucht ${zahl(daten.band_mm / 10)} cm Band und rund ${zeit}.` + (knapp ? ` Auf der Kassette sind nur noch ${zahl(daten.rest_mm / 10)} cm.` : '');
  $('#bilanz').classList.toggle('knapp', knapp);
}

function stoere(text, nurHinweis = false) {
  $('#matte').classList.add('stoerung');
  $('#matte').classList.toggle('hinweis-nur', nurHinweis);
  if (nurHinweis) $('#stuecke').replaceChildren();
  $('#matte-text').textContent = text;
  $('#bilanz').textContent = '';
  $('#drucken').disabled = true;
}

function zeichneMatte(daten) {
  const matte = $('#matte'), m = grund.masse, einzeln = daten.etiketten.length === 1;
  matte.classList.toggle('eins', einzeln);
  matte.classList.toggle('liste', !einzeln);
  // Ohne Schnittmarken gehört das Leerband des Druckers an beiden Enden zum fertigen Etikett
  const leerband = e => (e.laenge_mm - e.spalten / m.spalten_je_mm > 1 ? m.vorlauf_mm : 0);
  if (einzeln) {
    const e = daten.etiketten[0], vorlauf = leerband(e);
    matte.style.setProperty('--mm', Math.max(3, Math.min(13, (matte.clientWidth - 60) / e.laenge_mm)));
    const marken = [];
    for (let cm = 0; cm * 10 <= e.laenge_mm; cm++) marken.push(el('b', { style: `left:calc(var(--mm) * ${cm * 10}px)` }, String(cm)));
    $('#stuecke').replaceChildren(el('figure', { className: 'stueck' }, el('div', { className: 'lineal', 'aria-hidden': 'true' }, marken),
      bandstueck(daten.bilder[e.bild], e.spalten, { vorlauf, schnitt: !vorlauf })));
    $('#matte-text').textContent = `${zahl(e.laenge_mm)} mm lang` + (vorlauf ? `, die schraffierten ${zahl(m.vorlauf_mm)} mm an beiden Enden lässt der Drucker immer leer.` : ' von Schnitt zu Schnitt.')
      + (z.modus === 'eins' && platzhalter().length ? ' Platzhalter füllst du unter "Ganze Liste".' : '');
    return;
  }
  // Wenige Etiketten dürfen groß sein, viele sollen zusammen ins Bild passen
  const gesamt = daten.etiketten.reduce((summe, e) => summe + e.laenge_mm + 5, 0);
  matte.style.setProperty('--mm', Math.max(4.4, Math.min(8, 1.8 * matte.clientWidth / gesamt)));
  $('#stuecke').replaceChildren(...daten.etiketten.map((e, n) => (e.bild === null ? null : el('figure', { className: 'stueck' },
    bandstueck(daten.bilder[e.bild], e.spalten, { vorlauf: leerband(e), schnitt: !leerband(e) }),
    el('figcaption', {}, el('b', {}, String(n + 1)), el('span', {}, `${zahl(e.laenge_mm)} mm${e.kopien > 1 ? `, ${e.kopien} Stück` : ''}`))))).filter(Boolean));
  const fehlen = daten.etiketten.filter(e => e.bild === null).length;
  $('#matte-text').textContent = [
    daten.teile > 1 && z.art[z.modus] === 'streifen' ? `Kommt in ${daten.teile} Streifen aus dem Drucker.` : '',
    fehlen ? `${fehlen} weitere Etiketten sind hier nicht abgebildet.` : '',
  ].join(' ').trim();
}

// Drucker, Band und Aufträge -------------------------------------------------------

const LAGE = {
  ruht: 'Nicht verbunden. Zum Drucken verbindet sich die Seite von selbst.', sucht: 'Sucht den Drucker.', verbunden: 'Verbunden und bereit.',
  druckt: 'Druckt gerade.', fehlt: 'Der Drucker ist nicht zu sehen.', fehler: 'Es gibt ein Problem.',
};
const KURZ = { ruht: 'bereit', sucht: 'wird gesucht', verbunden: 'verbunden', druckt: 'druckt', fehlt: 'nicht da', fehler: 'mit Problem' };
const erledigtSeit = new Map();
let stand = null, ersterStand = true, statusUhr, gezeigteAuftraege = '';

async function pruefeStand() {
  clearTimeout(statusUhr);
  try {
    zeigeStand(await api('/api/status'));
  } catch (fehler) {
    $('#drucker-text').textContent = 'Server antwortet nicht';
    $('#drucker-licht').className = 'licht fehler';
    $('#drucker-lage').textContent = fehler.message;
  }
  const lebhaft = stand && (stand.drucker.stand === 'sucht' || stand.auftraege.some(a => a.aktionen.length));
  clearTimeout(statusUhr);
  statusUhr = setTimeout(pruefeStand, document.hidden ? 8000 : lebhaft ? 700 : 3500);
}

function zeigeStand(neu) {
  const vorher = stand;
  stand = neu;
  const d = neu.drucker;
  $('#drucker-text').textContent = `${d.probe ? 'Probedrucker' : 'Drucker'} ${KURZ[d.stand]}`;
  $('#drucker-licht').className = `licht ${d.stand}`;
  $('#drucker-name').textContent = d.probe ? 'Probedrucker' : 'LetraTag 200B';
  $('#drucker-lage').textContent = d.meldung || LAGE[d.stand];
  $('#drucker-info').replaceChildren(...Object.entries({ Name: d.name, Modell: d.modell, Firmware: d.firmware, Signal: d.signal && `${d.signal} dBm` })
    .filter(([, wert]) => wert).flatMap(([k, wert]) => [el('dt', {}, k), el('dd', {}, String(wert))]));
  $('#probe').checked = d.probe;
  $('#trennen').disabled = d.stand !== 'verbunden';

  const band = neu.band;
  $('#band-text').textContent = `Band ${band.farbe}, noch ${band.rest_mm >= 1000 ? `${zahl(band.rest_mm / 1000, 1)} m` : `${zahl(band.rest_mm / 10)} cm`}`;
  $('#band-farbe').style.background = BANDFARBEN[band.farbe];
  document.documentElement.style.setProperty('--bandgrund', BANDFARBEN[band.farbe]);
  if (document.activeElement !== $('#band-rest')) $('#band-rest').value = Math.round(band.rest_mm / 10);
  for (const knopf of $('#band-farben').children) knopf.setAttribute('aria-checked', knopf.dataset.farbe === band.farbe);
  if (vorschauOffen || (vorher && vorher.band.rest_mm !== band.rest_mm && letzteVorschau)) {
    vorschauOffen = false; // der Server war weg und ist wieder da, oder das Band ist kürzer geworden
    planeVorschau();
  }
  zeigeAuftraege();
}

const TEXTE = {
  wartet: a => (a.haengt_an ? 'Wartet auf deine Entscheidung beim Auftrag davor.' : 'Wartet, bis der Auftrag davor fertig ist.'),
  sucht: a => a.meldung,
  druckt: a => a.meldung || (a.teile > 1 ? `Druckt Stück ${a.teil} von ${a.teile}.` : 'Druckt.'),
  schneiden: a => `Stück ${a.teil - 1} von ${a.teile} ist fertig. Am Drucker abschneiden, dann weiter.`,
  angehalten: a => `${a.meldung} Es fehlen noch ${a.teile - a.teil + 1} von ${a.teile} Stücken.`,
  fehler: a => a.meldung,
  unklar: a => a.meldung,
  fertig: a => (a.anzahl === 1 ? 'Das Etikett ist fertig.' : `${a.anzahl} Etiketten sind fertig.`),
  abgebrochen: a => `Abgebrochen. ${a.meldung}`,
};
const KNOEPFE = {
  weiter: a => ({ unklar: 'Ist herausgekommen', angehalten: 'Weiterdrucken' }[a.stand] ?? 'Abgeschnitten, weiter'),
  nochmal: () => 'Noch einmal',
  abbrechen: a => (a.stand === 'wartet' ? 'Entfernen' : 'Abbrechen'),
};

function auftragskarte(a) {
  const tu = was => versuche(async () => { await api(`/api/auftraege/${a.nr}/${was}`, {}); pruefeStand(); });
  const probebild = a.stand === 'fertig' && stand.drucker.probe && stand.probestreifen > 0;
  return el('article', { className: `auftrag ${a.stand}`, 'data-nr': a.nr },
    el('div', { className: 'auftrag-kopf' }, el('span', { title: a.titel }, a.titel), el('span', { className: 'hinweis' }, a.herkunft)),
    a.aktionen.length ? el('progress', { max: 1 }) : null,
    el('p', { className: 'hinweis' }, TEXTE[a.stand](a)),
    probebild ? el('div', { className: 'probebild' }, el('img', { src: `/api/probestreifen/${stand.probestreifen - 1}.png`, alt: 'Was der Probedrucker empfangen hat' })) : null,
    a.aktionen.length ? el('div', { className: 'knopfreihe' }, a.aktionen.map((was, n) => el('button', {
      className: `knopf klein${n === 0 && a.aktionen.length > 1 ? ' haupt' : ''}`, onclick: tu(was),
    }, KNOEPFE[was](a)))) : null);
}

function zeigeAuftraege() {
  const jetzt = Date.now(), fertige = new Set(stand.auftraege.filter(a => !a.aktionen.length).map(a => a.nr));
  // Nach einem Neustart vergibt der Server die Nummern neu
  for (const nr of erledigtSeit.keys()) if (!fertige.has(nr)) erledigtSeit.delete(nr);
  // Was beim Öffnen der Seite schon fertig war, braucht keine Karte mehr
  for (const nr of fertige) if (!erledigtSeit.has(nr)) erledigtSeit.set(nr, ersterStand ? 0 : jetzt);
  ersterStand = false;
  const sichtbar = stand.auftraege.filter(a => a.aktionen.length || jetzt - erledigtSeit.get(a.nr) < 15000);
  // Nur neu aufbauen, wenn sich etwas geändert hat, sonst verschwindet der Knopf unter der Maus
  const schluessel = JSON.stringify(sichtbar.map(a => [a.nr, a.stand, a.teil, a.meldung, a.haengt_an])) + stand.probestreifen;
  if (schluessel !== gezeigteAuftraege) {
    gezeigteAuftraege = schluessel;
    $('#auftraege').replaceChildren(...sichtbar.map(auftragskarte));
  }
  for (const a of sichtbar) {
    const balken = $(`.auftrag[data-nr="${a.nr}"] progress`);
    if (balken) balken.value = (a.teil - 1 + a.anteil) / a.teile;
  }
}

// Ein Doppelklick soll nicht doppelt drucken. Der Server ist oft schon vor dem zweiten Klick fertig,
// deshalb hält die Sperre eine Sekunde länger als die Anfrage.
let gesperrt = false;
async function druckeEinmal(was) {
  if (gesperrt) return;
  gesperrt = true;
  try {
    await api('/api/drucken', was);
    setTimeout(() => { gesperrt = false; }, 1000);
  } catch (fehler) {
    gesperrt = false;
    throw fehler;
  }
  pruefeStand();
}

const drucke = versuche(async () => { if (!$('#drucken').disabled) await druckeEinmal(anfrage()); });

// Vorlagen und Verlauf ----------------------------------------------------------------

async function karte(name, etikett, beimLaden, eigene) {
  const matte = el('div', { className: 'minimatte' });
  const daten = await api('/api/vorschau', { etiketten: [etikett], art: 'streifen', marken: 'ohne', rand_mm: 2 }).catch(() => null);
  if (daten) {
    const e = daten.etiketten[0];
    matte.style.setProperty('--mm', Math.min(4, 215 / e.laenge_mm));
    matte.append(bandstueck(daten.bilder[0], e.spalten));
  }
  const loesche = versuche(async () => {
    if (!confirm(`Vorlage "${name}" löschen?`)) return;
    await api(`/api/vorlagen/${encodeURIComponent(name)}`, undefined, 'DELETE');
    zeigeVorlagen();
  });
  return el('div', { className: 'vorlagenkarte' }, el('button', { onclick: beimLaden }, matte, el('strong', {}, name)),
    eigene ? el('button', { className: 'weg', title: 'Vorlage löschen', 'aria-label': `Vorlage ${name} löschen`, onclick: loesche }, '✕') : null);
}

const zeigeVorlagen = versuche(async () => {
  const eigene = await api('/api/vorlagen'), dialog = $('#vorlagen-dialog');
  const nimm = etikett => versuche(async () => { await lade(etikett, { modus: z.modus }); dialog.close(); });
  const reihe = async (liste, sind) => el('div', { className: 'vorlagenliste' }, await Promise.all(Object.entries(liste).map(([name, e]) => karte(name, e, nimm(e), sind))));
  $('#vorlagen').replaceChildren(
    el('p', { className: 'gruppe' }, 'Eigene'),
    Object.keys(eigene).length ? await reihe(eigene, true) : el('p', { className: 'leer' }, 'Noch keine. Gestalte ein Etikett und speichere es über "Als Vorlage speichern".'),
    el('p', { className: 'gruppe' }, 'Beispiele zum Anfangen'), await reihe(BEISPIELE, false));
  if (!dialog.open) dialog.showModal();
});

function verlaufszeile(v, dialog) {
  const einzeln = v.anfrage.etiketten?.length === 1;
  const bearbeitbar = einzeln || (v.anfrage.liste?.text !== undefined && typeof v.anfrage.liste.vorlage === 'object');
  const bearbeite = versuche(async () => {
    await (einzeln ? lade(v.anfrage.etiketten[0]) : lade(v.anfrage.liste.vorlage, { modus: 'liste', liste: v.anfrage.liste.text }));
    dialog.close();
  });
  const nochmal = versuche(async () => { await druckeEinmal(v.anfrage); dialog.close(); });
  const anzahl = v.von > v.anzahl ? `${v.anzahl} von ${v.von} Etiketten` : v.anzahl === 1 ? 'Ein Etikett' : `${v.anzahl} Etiketten`;
  return el('div', { className: 'verlaufszeile' },
    el('small', {}, new Date(v.zeit).toLocaleString('de-DE', { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' })),
    el('div', {}, v.titel, el('small', {}, `${anzahl}, ${zahl(v.band_mm / 10)} cm Band, ${v.herkunft}`)),
    el('div', { className: 'knopfreihe' },
      bearbeitbar ? el('button', { className: 'knopf klein', onclick: bearbeite }, 'Bearbeiten') : null,
      v.anfrage.etiketten || v.anfrage.liste ? el('button', { className: 'knopf klein', onclick: nochmal }, 'Noch einmal drucken') : null));
}

const zeigeVerlauf = versuche(async () => {
  const eintraege = await api('/api/verlauf'), dialog = $('#verlauf-dialog');
  $('#verlauf').replaceChildren(...(eintraege.length ? eintraege.map(v => verlaufszeile(v, dialog)) : [el('p', { className: 'leer' }, 'Noch nichts gedruckt.')]));
  if (!dialog.open) dialog.showModal();
});

// Start ----------------------------------------------------------------------------------

function zeigeAlles() {
  zeigeEditor();
  zeigeForm();
  zeigeDruck();
  geaendert();
}

// Übernimmt gültige Zahlen beim Tippen. Beim Verlassen steht wieder die Zahl im Feld, die wirklich gilt
function liesZahl(feld, tu, gilt) {
  const eingabe = $(feld);
  const gueltig = () => eingabe.value !== '' && eingabe.checkValidity();
  eingabe.addEventListener('input', () => { if (gueltig()) { tu(+eingabe.value); geaendert(); } });
  eingabe.addEventListener('change', () => {
    if (gueltig()) return;
    if (eingabe.value !== '' || eingabe.validity.badInput) melde(`Hier geht eine Zahl von ${eingabe.min} bis ${eingabe.max}.`);
    eingabe.value = gilt();
  });
}

function verdrahte() {
  $('#neu').onclick = () => { Object.assign(z, { etikett: leeresEtikett(), gewaehlt: 0, kopien: 1, modus: 'eins' }); zeigeAlles(); $('.textzeile input').focus(); };
  $('#vorlagen-knopf').onclick = zeigeVorlagen;
  $('#verlauf-knopf').onclick = zeigeVerlauf;
  $('#als-vorlage').onclick = () => { $('#name-dialog').showModal(); $('#name').select(); };
  $('#name-abbrechen').onclick = () => $('#name-dialog').close();
  $('#name-form').onsubmit = versuche(async () => {
    const name = $('#name').value.trim();
    await api(`/api/vorlagen/${encodeURIComponent(name)}`, z.etikett, 'PUT');
    melde(`Vorlage "${name}" ist gespeichert.`);
  });
  $('#negativ').onchange = e => { z.etikett.negativ = e.target.checked; geaendert(); };
  liesZahl('#laenge', w => { z.etikett.laenge_mm = w; }, () => z.etikett.laenge_mm);
  liesZahl('#rand', w => { z.rand_mm = w; }, () => z.rand_mm);
  liesZahl('#kopien', w => { z.kopien = Math.round(w); }, () => z.kopien);
  $('#gleich').onchange = e => { z.gleich = e.target.checked; geaendert(); };
  $('#liste').oninput = e => { z.liste = e.target.value; geaendert(); };
  $('#liste-datei').onclick = () => $('#liste-wahl').click();
  $('#liste-wahl').onchange = async e => {
    const datei = e.target.files[0];
    if (!datei) return;
    const bytes = await datei.arrayBuffer();
    // Tabellen aus Excel sind oft noch in der alten Windows-Kodierung
    try { z.liste = new TextDecoder('utf-8', { fatal: true }).decode(bytes); } catch { z.liste = new TextDecoder('windows-1252').decode(bytes); }
    e.target.value = '';
    zeigeDruck();
    geaendert();
  };
  $('#drucken').onclick = drucke;
  document.addEventListener('keydown', e => {
    if (e.key !== 'Enter' || !(e.ctrlKey || e.metaKey) || e.repeat || $('dialog[open]')) return;
    e.preventDefault();
    drucke();
  });

  const drucker = was => versuche(async () => { zeigeStand(await api(`/api/drucker/${was}`, {})); pruefeStand(); });
  $('#suchen').onclick = drucker('suchen');
  $('#trennen').onclick = drucker('trennen');
  $('#probe').onchange = async e => { await drucker(e.target.checked ? 'probe' : 'echt')(); if (stand) $('#probe').checked = stand.drucker.probe; };
  $('#testdruck').onclick = versuche(async () => { await api('/api/testdruck', {}); $('#drucker-menue').hidePopover(); pruefeStand(); });

  const band = versuche(async werte => { await api('/api/band', werte, 'PUT'); pruefeStand(); planeVorschau(); });
  $('#band-farben').replaceChildren(...grund.farben.map(f => el('button', { type: 'button', role: 'radio', 'data-farbe': f, onclick: () => band({ farbe: f }) },
    el('i', { className: 'farbe', style: `background:${BANDFARBEN[f]}` }), f)));
  document.querySelectorAll('[data-kassette]').forEach(k => { k.onclick = () => band({ laenge_mm: +k.dataset.kassette }); });
  $('#band-rest').onchange = e => {
    if (e.target.checkValidity() && e.target.value !== '') band({ rest_mm: e.target.value * 10 });
    else melde('Bitte ganze Zentimeter von 0 bis 2000 eintragen.');
  };

  document.addEventListener('paste', versuche(async e => {
    // LibreOffice legt zu kopierten Zellen auch ein Bild in die Zwischenablage. Im Textfeld zählt der Text
    if (e.target.closest?.('textarea, input') && e.clipboardData.types.includes('text/plain')) return;
    const datei = [...e.clipboardData.files].find(d => d.type.startsWith('image/'));
    if (datei) { e.preventDefault(); await nimmBild(datei); }
  }));
  document.addEventListener('dragover', e => { if (e.dataTransfer.types.includes('Files')) e.preventDefault(); });
  document.addEventListener('drop', versuche(async e => {
    const datei = e.dataTransfer.files[0];
    if (!datei) return;
    e.preventDefault();
    if (!datei.type.startsWith('image/')) throw new Error('Hierher passen Bilder. Eine Tabelle lädst du unter "Ganze Liste".');
    await nimmBild(datei);
  }));
  let breite = innerWidth;
  addEventListener('resize', () => { if (innerWidth !== breite && letzteVorschau) { breite = innerWidth; zeichneMatte(letzteVorschau); } });
}

try {
  grund = await api('/api/grunddaten');
  verdrahte();
  pruefeStand();
  const gemerkt = JSON.parse(localStorage.getItem('etikettendrucker') ?? 'null');
  if (gemerkt?.etikett?.bausteine) {
    z = { ...z, ...gemerkt };
    zeigeAlles();
  } else {
    await lade(BEISPIELE.Kiste);
  }
} catch (fehler) {
  stoere(fehler.message);
}
