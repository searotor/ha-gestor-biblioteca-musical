'use strict';
// Everything that comes from files or people is added as text, never as HTML.

const $ = id => document.getElementById(id);
const main = $('main');
let state = { can_write: false, manages: false };
let shown = 0; // a slow answer must not replace a newer screen

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k.startsWith('on')) node.addEventListener(k.slice(2), v);
    else if (k in node && k !== 'list') node[k] = v;
    else node.setAttribute(k, v);
  }
  node.append(...children.flat(9).filter(c => c !== null && c !== undefined && c !== false && c !== ''));
  return node;
}

// Drawn here, so that nothing is fetched from outside.
const ICONS = {
  folder: ['M3 7a2 2 0 0 1 2-2h4l2 2.5h8a2 2 0 0 1 2 2V17a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z'],
  audio: ['M9 18V6l10-2v12', 'M9 18a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0z', 'M19 16a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0z'],
  image: ['M4 5h16v14H4z', 'M4 16l5-5 4 4 2.5-2.5L20 17', 'M15.5 9.5h.01'],
  text: ['M6 3h8l4 4v14H6z', 'M9 11h6M9 14h6M9 17h4'],
  file: ['M6 3h8l4 4v14H6z', 'M14 3v4h4'],
  video: ['M4 5h16v14H4z', 'M10 9l5 3-5 3z'],
  play: ['M8 5l11 7-11 7z'], stop: ['M7 7h10v10H7z'], before: ['M18 6l-9 6 9 6z', 'M6 6v12'], after: ['M6 6l9 6-9 6z', 'M18 6v12'], close: ['M6 6l12 12M18 6L6 18'],
  share: ['M12 15V4', 'M8 8l4-4 4 4', 'M6 12H5v8h14v-8h-1'],
  pause: ['M8 6v12', 'M16 6v12'], down: ['M6 9l6 6 6-6'], left: ['M15 5l-7 7 7 7'], more: ['M5 12h.01M12 12h.01M19 12h.01'], search: ['M17 11a6 6 0 1 1-12 0 6 6 0 0 1 12 0z', 'M15.5 15.5L20 20'],
  filter: ['M4 7h16M7 12h10M10 17h4'], plus: ['M12 5v14M5 12h14'], check: ['M5 13l4 4L19 7'], edit: ['M5 19l1-4L16 5l3 3L9 18z'], warn: ['M12 4l9 16H3z', 'M12 10v4M12 17h.01'],
  list: ['M9 6h11M9 12h11M9 18h11', 'M4 6h.01M4 12h.01M4 18h.01'], upload: ['M12 15V4', 'M8 8l4-4 4 4', 'M4 15v5h16v-5'], tag: ['M4 4h8l8 8-8 8-8-8z', 'M8 8h.01'], box: ['M4 5h16v4H4z', 'M5 9v10h14V9', 'M10 13h4'],
  clock: ['M20 12a8 8 0 1 1-16 0 8 8 0 0 1 16 0z', 'M12 7.5V12l3 2'], disk: ['M4 6c0-3 16-3 16 0v12c0 3-16 3-16 0z', 'M4 6c0 3 16 3 16 0', 'M4 12c0 3 16 3 16 0'], refresh: ['M19 12a7 7 0 1 1-2-5l2 2', 'M19 4v5h-5'],
  gear: ['M4 7h10M18 7h2M4 17h2M10 17h10', 'M18 7a2 2 0 1 1-4 0 2 2 0 0 1 4 0z', 'M10 17a2 2 0 1 1-4 0 2 2 0 0 1 4 0z'], info: ['M20 12a8 8 0 1 1-16 0 8 8 0 0 1 16 0z', 'M12 11v5M12 8h.01'], undo: ['M8 5L4 9l4 4', 'M4 9h10a5 5 0 0 1 0 10h-3'],
  trash: ['M4 7h16', 'M9 7V4h6v3', 'M6 7l1 13h10l1-13', 'M10 11v5M14 11v5'],
};
function icon(name) {
  const space = 'http://www.w3.org/2000/svg', svg = document.createElementNS(space, 'svg');
  svg.setAttribute('viewBox', '0 0 24 24'); svg.setAttribute('class', `icon i-${name}`); svg.setAttribute('aria-hidden', 'true');
  for (const d of ICONS[name]) { const line = document.createElementNS(space, 'path'); line.setAttribute('d', d); svg.append(line); }
  return svg;
}
function kindOf(name, video) {
  const end = name.includes('.') ? name.split('.').pop().toLowerCase() : '';
  if (video) return ['video', `Vídeo ${end.toUpperCase()}`];
  if (['flac', 'm4a', 'mp3'].includes(end)) return ['audio', `Canción ${end.toUpperCase()}`];
  if (['wav', 'aif', 'aiff', 'ogg', 'oga', 'opus', 'wma', 'aac', 'ape', 'wv', 'tta', 'mpc', 'dsf', 'dff', 'mp4', 'm4b', 'mka', 'ac3', 'dts', 'caf'].includes(end)) return ['audio', `Audio ${end.toUpperCase()}. No se puede editar, pero sí convertir`];
  if (['jpg', 'jpeg', 'png', 'gif', 'webp', 'bmp'].includes(end)) return ['image', 'Imagen'];
  if (end === 'lrc') return ['text', 'Letra'];
  return ['file', end ? `Archivo ${end.toUpperCase()}` : 'Archivo'];
}
const folderItem = (name, props, note = 'Carpeta') => el(props.href ? 'a' : 'div', { className: 'item', ...props }, icon('folder'),
  el('div', {}, name, el('div', { className: 'soft small' }, note)), el('span', { className: 'next', ariaHidden: 'true' }, '›'));
const fileItem = (name, video) => el('div', { className: 'item' }, icon(kindOf(name, video)[0]), el('div', {}, name, el('div', { className: 'soft small' }, kindOf(name, video)[1])));

// What is inside something, as a tree: `paths` are files with their folders.
function tree(paths) {
  const out = [], seen = new Set();
  for (const path of paths) {
    const parts = path.split('/');
    parts.forEach((name, n) => {
      const at = parts.slice(0, n + 1).join('/');
      if (seen.has(at)) return;
      seen.add(at);
      const row = el('div', { className: 'item' }, icon(n < parts.length - 1 ? 'folder' : kindOf(name)[0]), el('div', {}, name));
      row.style.paddingLeft = `${n * 24}px`;
      out.push(row);
    });
  }
  return el('div', { className: 'tree' }, out);
}

async function api(path, options = {}) {
  let r;
  try {
    r = await fetch('api/' + path, { ...options, headers: { 'X-MLM-Request': '1', ...options.headers } });
  } catch { throw Object.assign(new Error('No hay conexión con Home Assistant'), { retry: true }); }
  const body = await r.json().catch(() => null);
  if (!r.ok) throw Object.assign(new Error(body?.error || `Error ${r.status}`), { status: r.status, body, retry: r.status >= 500 && r.status !== 507 });
  return body;
}
const post = (path, data = {}) => api(path, { method: 'POST', body: JSON.stringify(data) }).finally(soon);

let toastTimer;
function toast(text) {
  $('toast').textContent = text; $('toast').hidden = false;
  clearTimeout(toastTimer); toastTimer = setTimeout(() => { $('toast').hidden = true; }, 6000);
}

const time = s => s ? `${Math.floor(Math.round(s) / 60)}:${String(Math.round(s) % 60).padStart(2, '0')}` : '';
const date = t => new Date(t * 1000).toLocaleString('es', { dateStyle: 'medium', timeStyle: 'short' });
const count = (n, one, many) => `${n} ${n === 1 ? one : many}`;
const songs = n => count(n, 'canción', 'canciones');
const content = a => [a.tracks > a.videos && songs(a.tracks - a.videos), a.videos > 0 && count(a.videos, 'vídeo', 'vídeos')].filter(Boolean).join(' y ');
const videoMark = text => { const node = icon('video'); node.removeAttribute('aria-hidden'); node.setAttribute('role', 'img'); node.setAttribute('aria-label', text); return el('span', { title: text }, node); };
const kbps = b => b ? `${Math.round(b / 1000)} kb/s` : '';
function quality(x) {
  const lossless = [].concat(x.formats || x.format || []).some(f => ['FLAC', 'ALAC'].includes(f));
  return [[].concat(x.formats || x.format || []).join(' y '),
    lossless ? [x.bitdepth && `${x.bitdepth} bits`, x.samplerate && `${x.samplerate / 1000} kHz`].filter(Boolean).join(' ') : kbps(x.bitrate)]
    .filter(Boolean).join(', ');
}

const regions = new Intl.DisplayNames('es', { type: 'region' });
function country(code) {
  const special = { XW: 'todo el mundo', XE: 'Europa', XU: 'país desconocido' };
  try { return code && (special[code] || regions.of(code)); } catch { return code; }
}

const STATES = {
  queued: 'Analizando', ready: 'En cola para importar', undoing: 'Deshaciendo', joining: 'Uniendo', discarding: 'Yendo a la papelera', waiting: 'En espera',
  done: 'Importado', rejected: 'Rechazado', discarded: 'Descartado',
};
const REASONS = {
  damaged_video: 'Hay algún vídeo que no se puede leer. Lo demás se puede importar.',
  only_videos: 'Son solo vídeos, y los servicios de información no los conocen. Comprueba sus datos antes de importarlos.',
  not_found: 'No se ha encontrado este álbum. Puedes pegar el enlace de la edición o importarlo con sus etiquetas.',
  low_similarity: 'Ninguna edición se parece lo suficiente. Elige la correcta, si está.',
  tracks_differ: 'Las canciones no coinciden del todo con las de la edición encontrada.',
  several_editions: 'Varias ediciones encajan igual de bien. Elige la tuya.',
  duplicate: 'Puede que este álbum ya esté en la biblioteca.',
  chosen_release: 'Comprueba que es esta edición.',
  choose_again: 'La edición elegida ya no está disponible. Elige otra.',
  missing_data: 'Faltan el artista o el álbum en las etiquetas. Elige una edición.',
  tags_at_risk: 'No se han escrito las etiquetas porque se perdería información.',
  service_down: 'Un servicio de información no responde.',
  service_busy: 'El servicio de letras o carátulas pide ir más despacio. Seguirá solo.',
  no_services: 'No hay ningún servicio de información activado. Puedes importarlo con sus etiquetas.',
  library_down: 'La biblioteca no está disponible. Se volverá a intentar.',
  not_allowed: 'La carpeta de red no permite escribir ahí. No se ha importado nada.',
  no_space: 'No hay espacio en la biblioteca. Libera espacio y vuelve a intentarlo.',
  undone: 'Importación deshecha: el álbum ha salido de la biblioteca. Puedes volver a importarlo, o descartarlo y quedará en la papelera.',
  not_analysed: 'No se ha podido analizar. Los archivos siguen aquí: vuelve a intentarlo o descártalo.',
  no_space_here: 'No hay espacio suficiente en Home Assistant. No se ha cambiado nada.',
  changed_since: 'No se ha deshecho: alguno de sus archivos ha cambiado o se ha movido desde que se importó.',
  already_there: 'Algunas canciones parecen estar ya en el álbum.',
  nothing_new: 'Todas las canciones que has subido están ya en el álbum. No hay nada que añadir.',
  folder_gone: 'Ese álbum ya no está en esa carpeta. Vuelve a leer la biblioteca y repite la búsqueda.',
  several_folders: 'Ese álbum está repartido en varias carpetas, así que no se puede completar desde aquí.',
  unreadable: 'No se ha añadido nada: hay un archivo en la carpeta del álbum que no se puede leer.',
  name_taken: 'No se ha añadido nada: ha aparecido otro archivo con el mismo nombre en la carpeta.',
  not_supported: 'La carpeta de red no permite añadir canciones con seguridad. No se ha cambiado nada.',
  other_gone: 'El otro álbum ya no está en espera. No se ha cambiado nada.',
  shared_folder: 'No se ha sustituido nada: en esa carpeta hay canciones de otro álbum. Consérvalos ambos, o separa antes las carpetas.',
  picture_gone: 'La imagen elegida ha caducado. No se ha cambiado nada: vuelve a elegirla.',
  corrected: 'Datos corregidos. Elige una edición o impórtalo con sus etiquetas.',
  failed: 'Ha fallado por un error inesperado. El detalle está en el registro de la aplicación.',
};
const DIFFERENCES = {
  album: 'título', artist: 'artista', year: 'año', tracks: 'canciones', missing_tracks: 'faltan canciones',
  unmatched_tracks: 'sobran canciones', country: 'país', label: 'sello', media: 'soporte', mediums: 'número de discos',
  catalognum: 'número de catálogo', albumdisambig: 'versión', album_id: 'identificador', data_source: null,
};

const EDIT_STATES = { queued: 'Guardando', undoing: 'Deshaciendo', done: 'Guardado', undone: 'Deshecho', failed: 'No se ha hecho', expired: 'Ya no se puede deshacer', purged: 'Borrado definitivamente' };
const EDIT_REASONS = {
  stopped: 'Un administrador de Home Assistant lo ha detenido. No se ha cambiado nada.',
  copy_damaged: 'Un archivo de la copia está dañado o no es lo que dice ser. No se ha cambiado nada de esta parte.',
  copy_gone: 'La copia ya no está disponible.',
  changed: 'Un archivo ha cambiado desde que abriste el editor. No se ha cambiado nada. Vuelve a abrir el álbum para ver cómo está ahora.',
  changed_since: 'No se ha deshecho: un archivo ha cambiado o se ha movido después. Deshaz antes los cambios más recientes.',
  nothing: 'No había nada que cambiar.',
  several_parts: 'Es un vídeo o tiene varias pistas de audio. No se convierte porque se perdería el resto.',
  no_time: 'Importar no puede tardar tanto. Extrae su audio después, desde el álbum.',
  no_sound: 'El vídeo no tiene sonido.',
  several_sounds: 'El vídeo tiene varias pistas de sonido, y no se puede saber cuál quieres.',
  not_an_mp4: 'Por dentro no es un MP4, así que cambiarle la extensión no serviría. No se ha cambiado nada: puedes extraer su audio.',
  unreadable: 'No se ha podido leer o guardar después de varios intentos. Revisa el archivo y el NAS.',
  too_long: 'Tardaba demasiado y se ha dejado. El original sigue como estaba.',
  cancelled: 'Cancelado antes de empezar.',
  damaged: 'El archivo está dañado: no se puede leer entero. No se ha convertido, y sigue como estaba.',
  protected: 'El archivo está protegido contra copia. No se puede convertir.',
  not_converted: 'El resultado no era igual de largo o no sonaba igual, así que no se ha guardado. El original sigue como estaba.',
  original_gone: 'No se ha deshecho: el original ya no está o ha cambiado, y esta es la única copia que queda.',
  new_gone: 'No se ha tocado el original: el archivo convertido ya no está o no se puede leer.',
  invalid: 'No se ha cambiado nada.',
  changed_folder: 'La carpeta ha cambiado mientras tanto. No se ha cambiado nada: vuelve a mirar qué hay dentro.',
  folder_gone: 'La carpeta ya no está donde estaba. No se ha cambiado nada.',
  occupied: 'Ya hay algo con ese nombre en el destino. No se ha sobrescrito ni mezclado nada.',
  not_emptied: 'No se ha podido borrar todo: la carpeta de red no lo permite. Lo que quede sigue en la papelera.',
  not_empty: 'No se ha deshecho: la carpeta ya tiene algo dentro.',
  tags_at_risk: 'No se ha cambiado nada: al escribir se perdería información de un archivo.',
  audio_at_risk: 'No se ha cambiado nada: al escribir se alteraría el audio de un archivo.',
  unsupported: 'No se ha cambiado nada: un archivo está dañado o no es de un tipo admitido.',
  no_space: 'No hay espacio en la biblioteca. No se ha cambiado nada.',
  no_space_here: 'No hay espacio en Home Assistant para poder deshacer. No se ha cambiado nada.',
  not_allowed: 'La carpeta de red no permite cambiar ese archivo. No se ha cambiado nada.',
  undo_damaged: 'No se ha deshecho: los datos guardados para volver atrás no coinciden.',
  library_down: 'La biblioteca no está disponible. Se volverá a intentar.',
  edited_since: 'No se ha deshecho: la canción que ocupa su sitio ha cambiado o se ha movido después.',
  repaired_gone: 'La copia preparada ya no está. No se ha cambiado nada: vuelve a empezar.',
  failed: 'Ha fallado por un error inesperado. El detalle está en el registro de la aplicación.',
};
// Why a song cannot be read.
const INSIDE = { mp3: 'MP3', flac: 'FLAC', mp4: 'M4A', aac: 'AAC sin envoltorio', ogg: 'OGG', opus: 'Opus', wav: 'WAV', aiff: 'AIFF', ape: 'APE', wv: 'WavPack', wma: 'WMA', mka: 'Matroska' };
const CAUSES = {
  empty: 'Está vacío: no tiene nada dentro.',
  blank: 'Solo tiene ceros: parece una copia que no terminó.',
  headless: 'Le falta la parte que dice cómo leerlo, así que no puede sonar.',
  cut: 'Está cortado: le falta el final.',
  structure: 'Puede sonar bien, pero por dentro está montado de una forma que no permite cambiar sus datos con seguridad.',
  damaged: 'Está dañado.',
  gone: 'Ya no está en su sitio. Si lo has movido por otro medio, vuelve a leer la biblioteca.',
  not_allowed: 'No hay permiso para leerlo. Revisa los permisos en el NAS.',
  unreadable: 'No se ha podido abrir.',
  lyrics: 'La canción está bien, pero no se puede leer su archivo de letra (.lrc).',
};
const whyBroken = f => f.cause === 'other_kind' ? `Por dentro es un ${INSIDE[f.kind]}, aunque su nombre termina en .${f.path.split('.').pop()}.` : CAUSES[f.cause] || CAUSES.damaged;
const HOPELESS = {
  ...CAUSES, fine: 'Ya se puede leer: no hace falta repararlo.', no_sound: 'No se ha encontrado dentro ningún sonido que se pueda recuperar.',
  other_codec: 'Su sonido es de un tipo que no se puede guardar en un archivo editable sin convertirlo.', several_parts: 'Es un vídeo o tiene varias pistas de audio, y al repararlo se perdería el resto.',
  protected: 'Está protegido contra copia.', too_long: 'Tardaba demasiado y se ha dejado.', bad_upload: 'La copia que has subido tampoco se puede leer, o su contenido no corresponde a su extensión.',
};
// name, label, and whether it goes in "Más datos"
const FIELDS = [
  ['title', 'Título'], ['artist', 'Artista'], ['albumartist', 'Artista del álbum'], ['album', 'Álbum'], ['year', 'Año'], ['genres', 'Género'],
  ['disc', 'Disco'], ['track', 'Número'], ['composer', 'Compositor', true], ['title_sort', 'Título para ordenar', true], ['artist_sort', 'Artista para ordenar', true],
  ['albumartist_sort', 'Artista del álbum para ordenar', true], ['album_sort', 'Álbum para ordenar', true], ['composer_sort', 'Compositor para ordenar', true],
  ['comments', 'Comentario', true],
];
const NUMBERS = ['year', 'disc', 'track'];
const LABELS = { ...Object.fromEntries(FIELDS), comp: 'Recopilación', lyrics: 'Letra', cover: 'Carátula', artist_image: 'Foto del artista', mb_albumid: 'Edición de MusicBrainz' };

// The way back. On a telephone it is the bar at the top.
const back = (href, text, more = '') => el('p', { className: `back ${more}` }, el('a', { href }, icon('left'), text));
const heading = t => el('th', { className: ['N.º', 'Duración'].includes(t) ? 'num' : '' }, t);

// --- Library ---------------------------------------------------------------------------------------

function art(album) {
  const none = () => el('div', { className: 'art noart', 'aria-hidden': 'true' }, '♪');
  const img = el('img', { className: 'art', src: `api/albums/${album.id}/cover?v=${state.edited || 0}`, alt: '', loading: 'lazy' });
  img.addEventListener('error', () => img.replaceWith(none()));
  return img;
}
function artistPhoto(name) {
  const img = el('img', { className: 'art', src: 'api/artist-image?' + new URLSearchParams({ artist: name, v: state.edited || 0 }), alt: '' });
  img.addEventListener('error', () => img.remove());
  return img;
}
// An album that is being saved says so, and stops saying it when it ends.
function albumCard(a) {
  const box = el('li', {}, albumLink(a), a.saving && el('a', { className: 'saving small', href: `#${a.saving}` }, 'Guardando cambios…'));
  if (a.saving) { const mine = filling, look = () => setTimeout(async () => {
    if (mine !== filling) return;
    try { const now = await api(`albums/${a.id}`); if (!now.saving) { box.replaceWith(albumCard(now)); markChosen(); } else look(); } catch (e) { if (e.status === 404) box.remove(); else look(); }
  }, 2000); look(); }
  return box;
}
const titleOf = a => a.album || a.path?.split('/').pop() || 'Sin título';
const albumLink = a => el('a', { className: 'album', href: `#album/${a.id}` }, art(a),
  el('span', { className: 'what' }, el('strong', {}, titleOf(a)), el('span', { className: 'who' }, a.albumartist || 'Artista desconocido'),
    el('span', { className: 'facts' }, [a.year || null, a.genres[0], a.formats.join(' y ')].filter(Boolean).join(' · '))),
  a.videos > 0 && el('span', { className: 'badge' }, videoMark(a.videos === a.tracks ? 'Álbum de vídeos' : `Tiene ${count(a.videos, 'vídeo', 'vídeos')}`)));

// Something is being read only if the folder is there.
const reading = () => (state.indexing || state.refresh || !state.index) && state.library?.readable;
function whyEmpty() {
  if (state.library && !state.library.readable) return 'La biblioteca no se puede leer. Revisa la carpeta configurada.';
  if (!reading()) return state.index?.files ? 'No se ha podido leer ninguna canción.' : 'En la carpeta no hay archivos FLAC, M4A ni MP3.';
  return 'Los álbumes aparecerán al terminar.';
}
function drawReading() {
  const box = $('reading');
  if (!box) return;
  box.hidden = !reading();
  if (box.hidden) return;
  if (!box.firstChild) box.append(el('progress', { max: 1, 'aria-label': 'Progreso de la lectura' }), el('p', { className: 'soft small' }));
  const [bar, text] = box.children, { done, total } = state.reading || {};
  if (total && done < total) {
    bar.value = done / total;
    text.textContent = `Leyendo la biblioteca: ${done} de ${count(total, 'canción', 'canciones')} (${Math.floor(100 * done / total)} %)`;
  } else {
    bar.removeAttribute('value');  // it moves without saying how much
    text.textContent = total ? 'Canciones leídas. Mirando las carátulas…' : 'Preparando la lectura de la biblioteca…';
  }
}

const wide = matchMedia('(min-width: 860px)'); // there is room for the list and the album
const KEYS = ['artista', 'falta', 'orden', 'genero', 'anos', 'q'];
const hashOf = q => { const p = new URLSearchParams(KEYS.filter(k => q[k]).map(k => [k, q[k]])); return '#biblioteca' + (p.size ? `?${p}` : ''); };
let query = {}, listed = null; // what the list is asked for, and what it shows
let filling = 0;
const results = $('results');
let loaded = { albums: 0, songs: 0, more: false, part: null };

// The headings are only for who reads the list in that order.
function partOf(a) {
  if (query.orden === 'genero') return a.genres[0] || 'Sin género';
  if (['recientes', 'antiguos'].includes(query.orden)) return a.year || 'Sin año';
  if (['nuevos', 'primeros'].includes(query.orden)) {
    const at = new Date(a.added * 1000), month = at.toLocaleDateString('es', { month: 'long', year: 'numeric' });
    return at.toDateString() === new Date().toDateString() ? 'Hoy' : month[0].toUpperCase() + month.slice(1);
  }
  return query.orden ? null : a.albumartist || 'Artista desconocido';
}
function addAlbums(node, albums) {
  for (const a of albums) {
    const now = partOf(a);
    if (now !== null && String(now).toLowerCase() !== loaded.part) { node.append(el('li', { className: 'part' }, el('h2', {}, now))); loaded.part = String(now).toLowerCase(); }
    node.append(albumCard(a));
  }
  loaded.albums += albums.length;
}
function ask1(offset) {
  const p = new URLSearchParams({ q: query.q || '', offset });
  for (const [name, key] of [['artist', 'artista'], ['missing', 'falta'], ['order', 'orden'], ['genre', 'genero'], ['years', 'anos']]) if (query[key]) p.set(name, query[key]);
  return api('albums?' + p);
}
// Fills the list again, with as much of it as there was. What there is stays until the new one is ready.
async function fillAlbums(keep = 0) {
  const mine = ++filling, albums = [];
  let songs = [], more = true;
  try {
    while (more && albums.length < Math.max(keep, 1)) {
      const found = await ask1(albums.length);
      if (mine !== filling) return false;
      if (!albums.length) songs = found.songs;
      albums.push(...found.albums); more = found.more;
    }
  } catch (e) {
    if (mine === filling) { listed = null; results.replaceChildren(el('p', { className: 'bad' }, e.message), el('button', { onclick: () => fillAlbums(keep) }, 'Volver a intentarlo')); }
    return false;
  }
  loaded = { albums: 0, more, part: null }; listed = hashOf(query);
  const node = el('ul', { className: `rows ${query.orden ? '' : 'by-artist'}` });
  addAlbums(node, albums);
  const next = el('button', { className: 'more', hidden: !more, onclick: async () => {
    next.disabled = true;
    try { const found = await ask1(loaded.albums); if (mine !== filling) return; addAlbums(node, found.albums); next.hidden = !found.more; markChosen(); } catch (e) { toast(e.message); } finally { next.disabled = false; }
  } }, 'Mostrar más');
  const none = !albums.length && !songs.length;
  results.replaceChildren(...none ? [el('p', { className: 'soft' }, KEYS.some(k => k !== 'orden' && query[k]) ? 'No se ha encontrado nada.' : whyEmpty())] : [node, next,
    ...(songs.length ? [el('h2', {}, 'Canciones'), el('ul', { className: 'list' }, songs.map(s => el('li', {}, el('a', { className: 'entry', href: `#album/${s.album_id}` },
      el('div', {}, s.title, el('div', { className: 'soft small' }, `${s.artist}. ${s.album}`)), el('span', { className: 'soft' }, time(s.length))))))] : [])]);
  markChosen();
  return true;
}
// The album that is open is marked in the list, whatever is being done with it.
let chosen = null;
function markChosen(show = false) {
  for (const a of results.querySelectorAll('.album')) {
    const on = a.getAttribute('href') === `#album/${chosen}`;
    on ? a.setAttribute('aria-current', 'true') : a.removeAttribute('aria-current');
    if (on && show && wide.matches) a.scrollIntoView({ block: 'nearest' });
  }
  for (const a of $('artists').querySelectorAll('a')) (a.dataset.name || '') === (query.artista || '') ? a.setAttribute('aria-current', 'true') : a.removeAttribute('aria-current');
}

// Something of what is asked for has changed. The album that is open stays.
function changeQuery(part) {
  query = { ...query, ...part }; lastList = hashOf(query);
  if (/^#?(biblioteca|$)/.test(location.hash.split('?')[0])) { history.replaceState(history.state, '', lastList); place = location.hash; }
  $('albums').scrollTop = 0; drawOrder();
  return fillAlbums();
}
function drawOrder() {
  // Those that can be turned round: the first way, the other one, and how each is told.
  const now = query.orden || '', turns = { ano: ['recientes', 'antiguos', 'Año, los más nuevos antes', 'Año, los más antiguos antes'], anadido: ['nuevos', 'primeros', 'Añadido, lo último antes', 'Añadido, lo primero antes'] };
  $('order').replaceChildren(...[['', 'Artista'], ['titulo', 'Título'], ['ano', 'Año'], ['genero', 'Género'], ['anadido', 'Añadido']].map(([v, text]) => {
    const turn = turns[v], on = turn ? turn.includes(now) : v === now, back = on && now === turn?.[1];
    const more = turn && on ? back ? ' ↑' : ' ↓' : '';
    return el('button', { 'aria-pressed': String(on), 'aria-label': turn && on ? `${turn[back ? 3 : 2]}. Pulsa para darle la vuelta` : `Ordenar por ${text.toLowerCase()}`,
      onclick: e => { const at = [...$('order').children].indexOf(e.currentTarget); changeQuery({ orden: !turn ? v : turn[on && !back ? 1 : 0] }); $('order').children[at].focus(); } }, text + more);
  }));
}
async function drawFilters() {
  const { genres, years } = await api('facets'), decades = new Map();
  if ($('filters').contains(document.activeElement)) return;
  for (const y of years) decades.set(Math.floor(y.year / 10) * 10, (decades.get(Math.floor(y.year / 10) * 10) || 0) + y.albums);
  const option = (value, text) => el('option', { value }, text);
  const pick = (name, label, options) => {
    const node = el('select', { 'aria-label': label, onchange: () => { node.classList.toggle('on', Boolean(node.value)); changeQuery({ [name]: node.value }); } }, options);
    if (query[name] && ![...node.options].some(o => o.value === query[name])) { // written in another way, or in no album
      const same = [...node.options].find(o => simple(o.value) === simple(query[name]));
      if (same) query[name] = same.value; else node.append(option(query[name], query[name]));
    }
    node.value = query[name] || ''; node.classList.toggle('on', Boolean(node.value));
    return node;
  };
  $('filters').replaceChildren(pick('genero', 'Género', [option('', 'Género'), ...genres.map(g => option(g.name, `${g.name} (${g.albums})`))]),
    pick('anos', 'Año', [option('', 'Año'), el('optgroup', { label: 'Décadas' }, [...decades].map(([d, n]) => option(`${d}-${d + 9}`, `${d} a ${d + 9} (${n})`))),
      el('optgroup', { label: 'Años' }, years.map(y => option(`${y.year}-${y.year}`, `${y.year} (${y.albums})`)))]),
    pick('falta', 'Le falta', [option('', 'Le falta'), option('caratula', 'Sin carátula'), option('año', 'Sin año'), option('letras', 'Con canciones sin letra')]));
}
async function drawArtists() {
  const all = await api('artists'), total = all.reduce((n, a) => n + a.albums, 0);
  const line = (name, text, albums) => { const a = el('a', { href: hashOf({ artista: name }) }, el('span', {}, text), el('span', { className: 'soft' }, albums)); a.dataset.name = name || ''; return a; };
  $('artists').replaceChildren(el('h2', { className: 'part' }, 'Artistas'), line('', 'Todos', total), ...all.filter(a => a.name).map(a => line(a.name, a.name, a.albums)));
  markChosen();
}
function drawNotes() {
  const root = /^#?(biblioteca|$)/.test(location.hash.split('?')[0]);
  $('notes').replaceChildren(...!wide.matches ? root ? aboutList() : [] : query.artista ? [el('p', { className: 'only' }, `Solo ${query.artista}. `, el('a', { href: '#biblioteca' }, 'Ver todos'))] : []);
  drawReading();
}
// What there is to say of the whole library, or of an artist.
function aboutList() {
  const artist = query.artista, i = state.index;
  return [!wide.matches && !artist && i?.at && el('p', { className: 'soft small' }, `${count(i.albums, 'álbum', 'álbumes')} al leerla el ${date(i.at)}`), artist && el('div', { className: 'head' }, artistPhoto(artist), el('div', {}, el('h1', {}, artist),
    el('div', { className: 'row' }, state.can_write && el('a', { className: 'button', href: '#editar?' + new URLSearchParams({ artista: artist }) }, icon('edit'), 'Editar el artista'), !wide.matches && el('a', { href: '#biblioteca' }, 'Ver todos los artistas')))),
    el('div', { id: 'reading', hidden: true }), !artist && state.can_write && forgottenBlock(true),
    !artist && state.can_write && state.others > 0 && el('p', { className: 'card' }, `${files(state.others)} en formatos que no se pueden editar. `, el('a', { href: '#formatos' }, 'Revisar')),
    !artist && state.can_write && state.problems > 0 && el('p', { className: 'card' }, `${files(state.problems)} con problemas, que no se ${state.problems === 1 ? 'puede' : 'pueden'} editar. `, el('a', { href: '#problemas' }, 'Ver qué les pasa'))].filter(Boolean);
}
// Beside the list, while no album is open.
function library() {
  if (!wide.matches) return [];
  setTimeout(drawReading);
  const i = state.index;
  return [!query.artista && el('h1', {}, 'Biblioteca'), !query.artista && i?.at && el('p', { className: 'soft' }, `${count(i.albums, 'álbum', 'álbumes')} al leerla el ${date(i.at)}`), ...aboutList(),
    el('p', {}, 'Elige un álbum de la lista para ver sus canciones.')];
}
// The list follows the address, and is not made again if it already shows that.
async function openLibrary(args, own) {
  if (own) {
    query = Object.fromEntries(KEYS.map(k => [k, args.get(k) || '']));
    if (document.activeElement !== $('search')) $('search').value = query.q;
    lastList = hashOf(query);
  }
  const was = lists.get(lastList), pane = $('albums');
  drawOrder(); drawNotes();
  if (listed === lastList) { // it is the same: only what has changed
    if (was) pane.scrollTop = was.y;
    if (own) fillAlbums(loaded.albums);
    markChosen(true);
    return;
  }
  drawFilters().catch(() => {}); drawArtists().catch(e => toast(e.message));
  if (await fillAlbums(was?.albums)) { pane.scrollTop = was?.y || 0; markChosen(!was); }
}

// What can be done with something, when there is no room for a button for each. `items`: icon, text, and an address or a function.
function moreButton(label, items, props = {}) {
  items = items.filter(Boolean);
  return items.length > 0 && el('button', { className: 'round', 'aria-label': label, 'aria-haspopup': 'dialog', ...props, onclick: e => {
    const box = el('dialog', { className: 'sheet', 'aria-label': label, onclose: () => box.remove(), onclick: x => { if (x.target === box) box.close(); } },
      el('div', {}, items.map(([name, text, go, danger]) => el(typeof go === 'string' ? 'a' : 'button', { className: `choose ${danger ? 'danger' : ''}`, ...(typeof go === 'string' ? { href: go } : {}), onclick: () => { box.close(); if (typeof go !== 'string') go(); } }, icon(name), text)),
        el('button', { className: 'choose', onclick: () => box.close() }, icon('close'), 'Cerrar')));
    const at = e.currentTarget.getBoundingClientRect();
    document.body.append(box); box.showModal();
    if (wide.matches) { box.style.margin = '0'; box.style.right = box.style.bottom = 'auto'; box.style.left = `${Math.max(8, Math.min(at.right - box.offsetWidth, innerWidth - box.offsetWidth - 8))}px`; box.style.top = `${Math.max(8, Math.min(at.bottom + 4, innerHeight - box.offsetHeight - 8))}px`; }
  } }, icon('more'), props.text);
}

const nameOf = s => s.title || s.path.split('/').pop();
const soundsOf = a => a.songs.filter(s => !s.video).map(s => ({ path: s.path, title: nameOf(s), artist: s.artist, album: titleOf(a), id: a.id }));
// The top of an album, the same in its songs and in its data. `tabs`: on which one, and how to go to the others.
function albumHead(a, tabs, choosing) {
  const pick = state.can_write && !a.saving && a.songs.some(s => s.editable), sounds = soundsOf(a);
  return el('div', { className: 'top' }, el('div', { className: 'head' }, art(a), el('div', {}, el('h1', {}, titleOf(a)),
    el('p', {}, el('a', { className: 'strong', href: hashOf({ artista: a.albumartist }) }, a.albumartist || 'Artista desconocido')),
    el('p', { className: 'soft small' }, [a.year || null, a.genres.join(', '), content(a), time(a.length), quality(a)].filter(Boolean).join(' · ')),
    el('p', { className: 'soft small pre' }, state.manages && a.path ? el('a', { href: folderLink(a.path) }, a.path) : a.path),
    el('div', { className: 'row acts' }, sounds.length > 0 && el('button', { onclick: () => play(sounds, 0) }, icon('play'), 'Reproducir'), choosing && el('button', { className: 'narrow', onclick: choosing }, icon('check'), 'Elegir'),
      state.ma_on && shareButton('albums', a, titleOf(a)),
      moreButton('Más acciones del álbum', [pick && a.songs.some(s => s.editable && !s.video) && ['search', 'Volver a identificar', `#identificar/${a.id}`],
        state.manages && a.path && ['box', 'Descargar', '#copias?' + new URLSearchParams({ ruta: a.path })], state.manages && a.path && ['folder', 'Ver su carpeta', folderLink(a.path)]], { className: 'round labelled', text: el('span', { className: 'narrow' }, 'Más') })))),
    pick && el('div', { className: 'seg tabs' }, [['canciones', 'Canciones'], ['datos', 'Datos y carátula'], ['letras', 'Letras']].map(([part, text]) => tabs.go && part !== 'canciones'
      ? el('button', { 'aria-pressed': String(part === tabs.on), onclick: e => { for (const b of e.currentTarget.parentNode.children) b.ariaPressed = String(b === e.currentTarget); tabs.go(part); } }, text)
      : el('a', { href: part === 'canciones' ? `#album/${a.id}` : `#editar?album=${a.id}${part === 'letras' ? '&parte=letras' : ''}`, ...(part === tabs.on && { 'aria-current': 'page' }) }, text))));
}

async function album(id) {
  const a = await api(`albums/${id}`);
  const several = new Set(a.songs.map(s => s.disc || 1)).size > 1, sounds = soundsOf(a);
  const pick = state.can_write && !a.saving && a.songs.some(s => s.editable), fixed = a.songs.filter(s => !s.editable).length;
  const boxes = a.songs.map(s => s.editable && !s.problem && el('input', { type: 'checkbox', className: 'box', value: s.id, 'aria-label': `Elegir ${nameOf(s)}`, onchange: () => mark() }));
  const text = el('strong', { role: 'status' }), some = el('button', { className: 'main', onclick: () => { location.hash = '#editar?' + new URLSearchParams({ canciones: boxes.filter(b => b?.checked).map(b => b.value).join(','), volver: id }); } });
  const bar = el('div', { className: 'row actions', hidden: true }, text, some, el('button', { onclick: () => { for (const b of boxes) if (b) b.checked = false; table.classList.remove('choosing'); mark(); } }, 'Quitar la selección'));
  const mark = () => {
    const n = boxes.filter(b => b?.checked).length;
    bar.hidden = !n; text.textContent = `${count(n, 'canción elegida', 'canciones elegidas')}`; some.replaceChildren(icon('edit'), n === 1 ? 'Editarla' : `Editar las ${n}`);
  };
  const edit = s => '#editar?' + new URLSearchParams({ canciones: s.id, volver: id });
  const can = s => [pick && s.editable && !s.problem && ['edit', s.video ? 'Editar el vídeo' : 'Editar la canción', edit(s)], state.ma_on && (!s.video || IN_PLAYERS.test(s.path)) && ['share', 'Compartir', () => shareIt('songs', s, nameOf(s))]].filter(Boolean);
  const more = a.songs.some(s => can(s).length);
  if (a.saving) { const mine = shown; setTimeout(() => { if (mine === shown) render(true); }, 2000); }
  const table = el('table', { className: 'songs' }, el('thead', {}, el('tr', {}, pick && el('th', { className: 'pick' }, el('span', { className: 'hide' }, 'Elegir')), el('th', { className: 'fit' }, el('span', { className: 'hide' }, 'Escuchar')),
    heading('N.º'), heading('Título'), el('th', { className: 'by' }, 'Artista'), el('th', { className: 'words' }, 'Letra'), heading('Duración'), more && el('th', { className: 'fit' }, el('span', { className: 'hide' }, 'Más')))),
    el('tbody', {}, a.songs.map((s, n) => el('tr', {}, pick && el('td', { className: 'pick' }, boxes[n]), el('td', { className: 'fit' }, s.video ? watchButton(s.path, nameOf(s)) : listenButton(s.path, sounds)),
      el('td', { className: 'num soft' }, (several ? `${s.disc}-` : '') + (s.track || '')),
      el('td', { className: 'name' }, pick && s.editable && !s.problem ? el('a', { href: edit(s) }, nameOf(s)) : nameOf(s), s.video ? el('div', { className: 'soft small mark' }, icon('video'), `Vídeo ${s.path.split('.').pop().toUpperCase()}`) : !s.has_lyrics && el('span', { className: 'tag warn' }, 'Sin letra'),
        s.problem && el('div', { className: 'small' }, state.can_write ? el('a', { className: 'warn', href: problemLink(s.path, `album/${id}`) }, 'No se puede editar. Ver qué le pasa') : el('span', { className: 'warn' }, 'Archivo con problemas'))),
      el('td', { className: 'by' }, s.artist), el('td', { className: 'words' }, s.video ? '' : s.has_lyrics ? 'Sí' : el('span', { className: 'warn strong' }, 'No')), el('td', { className: 'num soft' }, time(s.length)),
      more && el('td', { className: 'fit' }, moreButton(`Más acciones de ${nameOf(s)}`, can(s), { className: 'round plain' }))))));
  return [back(lastList, 'Biblioteca', 'list'), albumHead(a, { on: 'canciones' }, pick && (() => { if (!table.classList.toggle('choosing')) { for (const b of boxes) if (b) b.checked = false; mark(); } })),
    a.saving && el('p', { className: 'card' }, el('strong', {}, 'Guardando cambios'), '. Hasta que termine no se puede editar este álbum. ', el('a', { href: `#${a.saving}` }, 'Ver cómo va')),
    table,
    state.can_write && fixed > 0 && el('p', { className: 'soft small' }, `${files(fixed)} de este álbum no se ${fixed === 1 ? 'puede' : 'pueden'} editar por su formato.`),
    state.can_write && !a.saving && a.songs.some(s => s.video) && filmsBlock(id, a), bar];
}

// The videos of an album, and what can be done so that Music Assistant plays them.
function filmsBlock(id, a) {
  const node = el('section', {}, el('h2', {}, 'Vídeos en Music Assistant'), el('p', { className: 'soft small' }, 'Mirando los vídeos…')), of = new Map(a.songs.map(s => [s.path, s])), name = f => f.path.split('/').pop();
  const able = f => ['copy', 'convert', 'unknown'].includes(f.sound);
  const extract = async chosen => {
    const changed = chosen.filter(f => f.sound !== 'copy').length, words = chosen.length === 1 ? `Se creará una canción con el sonido de «${name(chosen[0])}», junto al vídeo` : `Se creará una canción con el sonido de cada uno de los ${chosen.length} vídeos, junto a ellos`;
    const how = !changed ? 'El sonido se copia tal cual.' : chosen.length === 1 ? chosen[0].sound === 'convert' ? 'Su sonido no es de un tipo que se pueda guardar tal cual: se convertirá a M4A de alta calidad.' : 'Si su sonido no se puede guardar tal cual, se convertirá a M4A de alta calidad.' : `En ${changed} habrá que convertirlo a M4A de alta calidad. En los demás se copia tal cual.`;
    if (!confirm(`${words}. Los vídeos no cambian. ${how} ¿Extraer?`)) return;
    try { const made = await convertThem({ to: 'suggested', videos: true, files: chosen.map(f => ({ path: f.path, version: f.version })) }); if (made) location.hash = `#conversion/${made.id}`; } catch (e) { toast(e.message); }
  };
  const rename = async chosen => {
    if (!confirm(`${chosen.length === 1 ? `«${name(chosen[0])}» pasará` : `${chosen.length} vídeos pasarán`} a terminar en .mp4, para que Music Assistant ${chosen.length === 1 ? 'lo' : 'los'} añada. Solo cambia el nombre: no se crea otro archivo, y se puede deshacer. ¿Cambiar?`)) return;
    try { location.hash = `#cambio/${(await post('videos/rename', { files: chosen.map(f => ({ path: f.path, version: f.version })) })).id}?` + new URLSearchParams({ volver: `album/${id}` }); } catch (e) { toast(e.message); }
  };
  api(`videos?album=${id}`).then(({ videos }) => {
    const sounds = videos.filter(able), names = videos.filter(f => f.renamable && !f.occupied);
    const bare = f => { const s = of.get(f.path); return f.known && f.editable && (!s?.title || !s.artist || !a.album); };
    node.replaceChildren(el('h2', {}, 'Vídeos en Music Assistant'),
      el('p', { className: 'soft small' }, 'Music Assistant añade los MP4 y los MPG como canciones. Los demás vídeos no los ve: para escucharlos allí, extrae su audio.'),
      (sounds.length > 1 || names.length > 1) && el('div', { className: 'row' }, sounds.length > 1 && el('button', { onclick: () => extract(sounds) }, `Extraer el audio de todos (${sounds.length})`),
        names.length > 1 && el('button', { onclick: () => rename(names) }, `Cambiar a .mp4 todos los M4V y MOV (${names.length})`)),
      el('ul', { className: 'list' }, videos.map(f => el('li', {}, el('div', {}, name(f)),
        el('div', { className: 'soft small' }, f.known ? 'Music Assistant ya lo admite tal como está.' : f.renamable ? 'Music Assistant no lo ve. Puedes extraer su audio, o cambiar su extensión a .mp4.' : 'Music Assistant no lo ve. Puedes extraer su audio.',
          f.sound === 'convert' && ' Su sonido habría que convertirlo a M4A.', f.sound === 'none' && ' No tiene sonido.', f.sound === 'several' && ' Tiene varias pistas de sonido, y no se puede saber cuál quieres.'),
        bare(f) && el('div', { className: 'warn small' }, 'Le faltan el título, el artista o el álbum: sin ellos, Music Assistant no lo pone en su álbum.'),
        f.taken.length > 0 && el('div', { className: 'soft small' }, 'Ya hay una canción con el mismo nombre.'),
        el('div', { className: 'row' }, bare(f) && of.get(f.path) && el('a', { className: 'button', href: '#editar?' + new URLSearchParams({ canciones: of.get(f.path).id, volver: id }) }, 'Completar sus datos'),
          able(f) && el('button', { 'aria-label': `Extraer el audio de ${name(f)}`, onclick: () => extract([f]) }, 'Extraer el audio'),
          f.renamable && !f.occupied && el('button', { 'aria-label': `Cambiar ${name(f)} a .mp4`, onclick: () => rename([f]) }, 'Cambiar a .mp4'))))));
  }).catch(e => node.replaceChildren(el('h2', {}, 'Vídeos en Music Assistant'), el('p', { className: 'bad' }, e.message)));
  return node;
}

const problemLink = (path, back) => '#problemas?' + new URLSearchParams({ ruta: path, volver: back });
// Those that cannot be read, beside the ones that can.
function brokenBlock(broken, from, others = true) {
  return el('div', { className: 'card' }, el('strong', {}, broken.length === 1 ? 'Hay una canción que no se puede editar' : `Hay ${broken.length} canciones que no se pueden editar`), others && el('p', { className: 'soft small' }, `Se ${broken.length === 1 ? 'queda como está' : 'quedan como están'}. Las demás se pueden editar con normalidad.`),
    el('ul', { className: 'list mending' }, broken.slice(0, 20).map(b => el('li', {}, el('div', { className: 'pre' }, b.path.split('/').pop()), el('div', { className: 'small warn' }, whyBroken(b)),
      !['gone', 'lyrics'].includes(b.cause) && el('a', { className: 'small', href: problemLink(b.path, from) }, 'Ver qué se puede hacer')))), broken.length > 20 && el('p', { className: 'small' }, `Y ${broken.length - 20} más.`));
}

// Asks for a conversion. If there is already something with that name, asks what to do.
async function convertThem(body) {
  const send = more => twice(confirmed => post('conversions', { ...body, ...more, ...confirmed }), n => `Son ${files(n)}. Puede tardar mucho. ¿Seguir?`);
  try { return await send({}); } catch (e) {
    if (!e.body?.taken) throw e;
    const some = e.body.taken;
    if (!confirm(`Ya hay archivos con el nombre que tendrían los nuevos:\n${some.slice(0, 5).join('\n')}${some.length > 5 ? '\n…' : ''}\n\nNo se sobrescriben. ¿Guardar los nuevos añadiendo «(2)» al nombre?`)) return null;
    return send({ rename: true });
  }
}

// --- Editing -----------------------------------------------------------------------------------------

let editing = false; // there are changes without saving
let told = null; // who wants to know that something has been touched
const touch = () => { editing = true; setTimeout(() => told?.()); };
const wasText = (values, same) => !same ? 'varios valores' : values[0] || 'vacío';
const SEVERAL = 'Varios valores';

// A box for one field of some songs. `change()` says what to write, or undefined if nobody touched it.
function fieldBox(name, label, values, long = false) {
  const same = values.every(v => v === values[0]), first = same ? values[0] ?? '' : '';
  const box = el(long ? 'textarea' : 'input', { ...(long ? { rows: 12 } : { type: 'text', inputMode: NUMBERS.includes(name) ? 'numeric' : 'text' }),
    value: first, placeholder: same ? '' : SEVERAL, 'aria-label': label });
  let touched = false;
  const was = el('span', { className: 'was', hidden: true }, icon('undo'), `Antes: ${wasText(values, same)}`);
  box.addEventListener('input', () => { touched = same ? box.value !== String(first) : true; was.hidden = !touched; box.classList.toggle('changed', touched); touch(); });
  return { name, box, was, values, node: el('label', { className: 'field' }, el('span', {}, label), box, !long && was), change: () => touched ? read(name, box.value) : undefined };
}
function read(name, text) {
  if (!NUMBERS.includes(name)) return text;
  if (!text.trim()) return null;
  if (!/^\d{1,4}$/.test(text.trim()) || !Number(text)) throw new Error(`«${LABELS[name]}» tiene que ser un número del 1 al 9999`);
  return Number(text);
}
const gather = boxes => Object.fromEntries(boxes.map(b => [b.name, b.change()]).filter(([, v]) => v !== undefined));

// Before and after of what is going to be saved. Resolves to whether to go on.
function review(lines, many) {
  return new Promise(done => {
    const box = el('dialog', { onclose: () => { box.remove(); done(box.returnValue === 'ok'); } }, el('h2', {}, 'Esto es lo que va a cambiar'),
      el('ul', { className: 'list' }, lines.map(([text, where]) => el('li', { className: 'entry' }, el('div', {}, text, where && el('div', { className: 'soft small pre' }, where))))),
      many > 100 && el('p', { className: 'warn' }, `Son ${count(many, 'archivo', 'archivos')}. Puede tardar varios minutos.`),
      el('div', { className: 'row' }, el('button', { className: 'main', onclick: () => box.close('ok') }, 'Guardar los cambios'), el('button', { onclick: () => box.close('') }, 'Seguir editando')));
    document.body.append(box); box.showModal();
  });
}
const shown1 = v => typeof v === 'boolean' ? (v ? 'sí' : 'no') : v === null || v === undefined || v === '' ? '' : `«${v}»`;
function put(name, before, after) {
  if (name === 'lyrics') return `Letra: ${!after ? 'quitada' : before ? 'sustituida' : 'añadida'}`;
  const text = !shown1(after) ? `borrado (era ${shown1(before)})` : shown1(before) ? `de ${shown1(before)} a ${shown1(after)}` : shown1(after);
  return `${LABELS[name]}: ${text}`;
}
function changesOf(boxes, where) {
  return boxes.filter(b => b.change() !== undefined).map(b => {
    const was = [...new Set(b.values.map(v => v ?? ''))];
    const before = was.length === 1 ? was[0] : was.map(v => v || 'vacío').slice(0, 4).join(', ') + (was.length > 4 ? '…' : '');
    return [put(b.name, before, b.change()), where];
  });
}

function pictureBlock(picture, scope, image, has) {
  const name = picture.kind === 'cover' ? 'Carátula' : 'Foto del artista';
  const frame = el('div', { className: 'frame' }, image);
  const folder = Object.keys(picture.folders).length > 0;
  let chosen; // undefined: as it is; null: remove
  const note = el('p', { className: 'soft small' });
  const embed = el('input', { type: 'checkbox' });
  const pictures = el('div');
  const put = (id, src) => { chosen = id; touch(); frame.replaceChildren(el('img', { className: 'art', src, alt: 'Imagen elegida' })); note.textContent = 'Se pondrá esta imagen al guardar.'; };
  const where = scope.album ? { album: scope.album } : scope.import && { import: scope.import };
  const look = async () => {
    note.textContent = 'Buscando carátulas…'; pictures.replaceChildren();
    try {
      const got = await api('covers?' + new URLSearchParams(where));
      note.textContent = !got.known ? 'No se sabe qué edición es. Identifica antes el álbum en MusicBrainz.' : got.down.length ? `No responde: ${got.down.join('; ')}.` : '';
      const none = () => { if (got.known && !pictures.querySelector('button')) note.textContent = `No se han encontrado imágenes de esta edición. ${note.textContent}`; };
      pictures.replaceChildren(el('div', { className: 'pictures' }, got.covers.map((c, n) => {
        const src = 'api/covers/picture?' + new URLSearchParams({ ref: c.ref }), img = el('img', { className: 'art', src, alt: '' });
        const button = el('button', { 'aria-label': `Elegir la imagen ${n + 1}`, onclick: async () => {
          note.textContent = 'Descargando la imagen…';
          try { put((await post('covers/take', { ref: c.ref })).id, src); pictures.replaceChildren(); } catch (e) { note.textContent = e.message; }
        } }, img, el('span', { className: 'small block' }, c.other_edition ? 'De otra edición' : c.front ? 'Portada' : 'Otra imagen'));
        const node = el('div', {}, button, el('div', { className: 'soft small' }, c.service === 'fanart.tv' ? [fromFanart(), '. ', ...rights(c)] : c.service));
        img.addEventListener('error', () => { node.remove(); none(); });
        return node;
      })));
      none();
    } catch (e) { note.textContent = e.message; }
  };
  const file = el('input', { type: 'file', accept: 'image/jpeg,image/png,image/webp', onchange: async () => {
    if (!file.files[0]) return;
    note.textContent = 'Preparando la imagen…';
    try {
      const picked = file.files[0], id = (await api('images', { method: 'POST', body: picked })).id, reader = new FileReader();
      reader.onload = () => put(id, reader.result);
      reader.readAsDataURL(picked);
    } catch (e) { note.textContent = e.message; }
    file.value = '';
  } });
  if (!folder && !scope.album) return { node: el('div', { className: 'card' }, el('strong', {}, name),
    el('p', { className: 'soft' }, 'Este artista no tiene una carpeta solo suya, así que no se le puede poner foto.')), value: () => undefined };
  return { value: () => chosen === undefined ? undefined : { scope, folders: picture.folders, image: chosen, embed: embed.checked },
    node: el('div', { className: 'card head' }, frame, el('div', {}, el('strong', {}, name),
      el('div', { className: 'row' }, where && el('button', { onclick: look }, 'Buscar carátula'), el('label', { className: 'button' }, 'Subir una imagen', file),
        has && el('button', { className: 'danger', onclick: () => { chosen = null; touch(); note.textContent = 'Se quitará al guardar.'; } }, 'Quitar')),
      scope.album && folder && el('label', { className: 'check' }, embed, 'Añadirla también dentro de las canciones que no la tengan'),
      !folder && el('p', { className: 'soft small' }, 'Esta carpeta tiene más de un álbum: la carátula irá solo dentro de las canciones.'), note, pictures)) };
}

// Of several songs, what is of the album goes first.
const FIRST = ['album', 'albumartist', 'artist', 'genres', 'year', 'disc'];
async function editScreen(args) {
  if (!state.can_write) return [el('h1', {}, 'Editar'), el('p', {}, 'Solo puedes consultar la biblioteca.')];
  const album = args.get('album'), artist = args.get('artista'), chosen = args.get('canciones'), mine = shown;
  const [got, whole] = await Promise.all([api('editable?' + new URLSearchParams(album ? { album } : artist ? { artist } : { songs: chosen })), album && api(`albums/${album}`)]);
  if (mine !== shown) return []; // another screen is open by now, perhaps with something to save
  if (!got.songs.length) return [back(album ? `#album/${album}` : args.get('volver') ? `#album/${args.get('volver')}` : '#biblioteca', 'Volver'), el('h1', {}, got.broken.length === 1 ? got.broken[0].path.split('/').pop() : 'Editar'), brokenBlock(got.broken, `editar?${args}`, false)];
  const list = got.songs, one = list.length === 1 && !artist, values = name => list.map(s => s.fields[name]);
  const home = album ? `#album/${album}` : artist ? '#biblioteca?' + new URLSearchParams({ artista: artist }) : `#album/${args.get('volver')}`;
  // Of an artist only what is common to all its albums. Titles and numbers of several songs go in the table.
  const wanted = FIELDS.filter(([n]) => artist ? ['artist', 'albumartist', 'albumartist_sort', 'genres'].includes(n) : one || !['title', 'track', 'title_sort'].includes(n));
  if (!one && !artist) wanted.sort((a, b) => (FIRST.indexOf(a[0]) + 1 || 9) - (FIRST.indexOf(b[0]) + 1 || 9));
  const boxes = wanted.map(([n, label]) => n === 'genres' ? genreBox(values(n)) : fieldBox(n, n === 'artist' && !one ? 'Artista de las canciones' : label, values(n)));
  const hidden = wanted.filter(([, , more]) => more && !artist).map(([n]) => n);
  const part = more => boxes.filter(b => hidden.includes(b.name) === more).map(b => b.node);

  const comp = el('input', { type: 'checkbox', checked: values('comp').every(Boolean), onchange: () => { compTouched = true; touch(); comp.indeterminate = false; } });
  let compTouched = false;
  comp.indeterminate = !comp.checked && values('comp').some(Boolean);

  const lyrics = one && fieldBox('lyrics', 'Letra', values('lyrics'), true);
  const lrc = el('input', { type: 'file', accept: '.lrc,.txt,text/plain', onchange: async () => {
    if (lrc.files[0]?.size > 200000) toast('Ese archivo es demasiado grande para ser una letra');
    else if (lrc.files[0]) { lyrics.box.value = await lrc.files[0].text(); lyrics.box.dispatchEvent(new Event('input')); }
    lrc.value = '';
  } });
  const discs = new Set(values('disc').map(d => d || 1)).size > 1;
  const rows = !one && !artist ? list.map(s => ({ path: s.path, video: s.video, title: s.fields.title || s.path.split('/').pop(), artist: s.fields.artist, album: s.fields.album, boxes: ['track', 'title', 'artist'].map(n => fieldBox(n, `${LABELS[n]} de ${s.fields.title || s.path}`, [s.fields[n]])), disc: s.fields.disc })) : [];
  for (const r of rows) if (!r.boxes[1].values[0]) r.boxes[1].box.placeholder = r.path.split('/').pop();
  const words = !one && !artist && list.some(s => !s.video) && albumLyrics(list.filter(s => !s.video));
  const image = got.picture && (album ? art({ id: album }) : got.picture.has ? artistPhoto(artist) : el('div', { className: 'art noart', 'aria-hidden': 'true' }, '♪'));
  const picture = got.picture && pictureBlock(got.picture, album ? { album: Number(album) } : { artist }, image, got.picture.has || !artist && list.some(s => s.has_cover));

  const save = el('button', { className: 'main', onclick: async () => {
    try {
      const fields = gather([...boxes, lyrics].filter(Boolean)), pic = picture?.value();
      if (compTouched) fields.comp = comp.checked;
      const each = Object.fromEntries(rows.map(r => [r.path, gather(r.boxes)]).filter(([, v]) => Object.keys(v).length));
      const texts = words ? words.chosen() : [];
      for (const t of texts) each[t.path] = { ...each[t.path], lyrics: t.text };
      if (!Object.keys(fields).length && !Object.keys(each).length && !pic) return toast('No has cambiado nada');
      const all = Object.keys(fields).length || pic?.scope.album; // otherwise only the songs that change
      const body = { fields, each, picture: pic, songs: list.filter(s => all || each[s.path]).map(s => ({ path: s.path, version: s.version })) };
      const lines = [...(pic ? [[`${pic.scope.album ? LABELS.cover : LABELS.artist_image}: ${pic.image ? 'la imagen elegida' : 'quitada'}`, '']] : []),
        ...changesOf([...boxes, lyrics].filter(Boolean), list.length > 1 ? songs(list.length) : ''),
        ...(compTouched ? [[`${LABELS.comp}: ${comp.checked ? 'sí' : 'no'}`, songs(list.length)]] : []),
        ...rows.flatMap(r => changesOf(r.boxes, r.path.split('/').pop())), ...texts.map(t => ['Letra: añadida', t.name])];
      if (!await review(lines, body.songs.length)) return;
      save.disabled = true;
      let made;
      try { made = await post('edits', body); } catch (e) {
        if (!e.body?.confirm) throw e;
        if (!confirm(`Vas a cambiar ${count(e.body.confirm, 'archivo', 'archivos')} de una vez. ¿Seguro que quieres guardar?`)) return;
        made = await post('edits', { ...body, confirmed: e.body.confirm });
      }
      editing = false; $('toast').hidden = true;
      location.hash = `#cambio/${made.id}?` + new URLSearchParams({ volver: home.slice(1) });
    } catch (e) { toast(e.message); } finally { save.disabled = false; }
  } }, 'Revisar y guardar');
  // How much there is to save, always in sight.
  const tally = el('strong', {}), reach = el('div', { className: 'soft small' }), leave = el('a', { className: 'button', href: home }), bar = el('div', { className: 'row actions' }, el('div', { className: 'grow', role: 'status' }, tally, reach), leave, save);
  const changed = b => { try { return b.change() !== undefined; } catch { return true; } };
  const recount = () => {
    const pic = picture?.value(), own = [...boxes, lyrics].filter(b => b && changed(b)).length + Number(compTouched) + Number(Boolean(pic));
    const texts = words ? words.chosen().map(t => t.path) : [], each = rows.reduce((n, r) => n + r.boxes.filter(changed).length, 0);
    const n = own + each + texts.length, all = [...boxes, lyrics].some(b => b && changed(b)) || compTouched || pic?.scope.album;
    const many = all ? list.length : new Set([...texts, ...rows.filter(r => r.boxes.some(changed)).map(r => r.path)]).size;
    tally.textContent = n ? `${count(n, 'dato cambiado', 'datos cambiados')}, sin guardar` : 'Sin cambios';
    reach.textContent = !n ? 'Solo cambia lo que toques. Un campo que dejes vacío se borra.' : `${many ? `Se guardará en ${songs(many)}. ` : ''}Podrás deshacerlo durante ${state.undo?.days} días.`;
    save.disabled = !n; leave.textContent = n ? 'Descartar' : 'Volver'; bar.classList.toggle('on', n > 0);
  };

  editing = false;
  const first = list[0].fields, sheet = list.map(s => ({ path: s.path, video: s.video, title: s.fields.title || s.path.split('/').pop(), artist: s.fields.artist, album: s.fields.album }));
  told = recount; recount();
  const ownWords = lyrics && [el('h2', {}, 'Letra'), list[0].lyrics_differ && el('p', { className: 'warn small' }, 'El archivo .lrc y la etiqueta tienen letras distintas. Se ve la de la etiqueta; si la cambias, se guardará en los dos.'),
      lyrics.box, el('div', { className: 'row' }, searchLyrics({ song: list[0].id }, t => { lyrics.box.value = t; lyrics.box.dispatchEvent(new Event('input')); }), el('label', { className: 'button' }, 'Cargar un archivo .lrc', lrc))];
  const data = el('div', {}, artist && el('p', { className: 'soft' }, `Lo que cambies se guardará en ${songs(list.length)} de todos sus álbumes.`),
    el('div', { className: 'fields' }, part(false)),
    !artist && el('label', { className: 'check' }, comp, 'Es una recopilación de varios artistas'),
    el('p', { className: 'soft small' }, 'Si hay varios artistas, sepáralos con punto y coma.'),
    hidden.length > 0 && el('details', {}, el('summary', {}, 'Más datos'), el('div', { className: 'fields' }, part(true))),
    picture?.node,
    !album && ownWords,
    rows.length > 0 && [el('h2', {}, 'Canción por canción'), el('div', { className: 'scroll' }, el('table', { className: 'edit' },
      el('thead', {}, el('tr', {}, el('th', {}), discs && el('th', { className: 'num' }, 'Disco'), ['N.º', 'Título', 'Artista'].map(t => el('th', {}, t)))),
      el('tbody', {}, rows.map(r => el('tr', {}, el('td', { className: 'fit' }, playButton(r, rows)), discs && el('td', { className: 'num' }, r.disc || ''), r.boxes.map(b => el('td', {}, b.box, b.was)))))))]);
  // The lyrics of the album are apart, but saved together with the rest.
  const verses = album && ownWords ? el('div', {}, ownWords) : words && el('div', {}, words.node, album && el('ul', { className: 'list' }, list.filter(s => !s.video).map(s => el('li', {}, el('a', { className: 'entry', href: '#editar?' + new URLSearchParams({ canciones: s.id, volver: album }) },
    el('div', {}, s.fields.title || s.path.split('/').pop()), el('span', { className: s.fields.lyrics ? 'soft' : 'warn' }, s.fields.lyrics ? 'Con letra' : 'Sin letra'))))));
  const turn = on => { if (!album) return; const lyrics = on === 'letras'; data.hidden = lyrics; if (verses) verses.hidden = !lyrics; none.hidden = !lyrics || Boolean(verses); };
  const none = el('p', { className: 'soft', hidden: true }, 'En este álbum no hay canciones a las que poner letra.');
  const start = args.get('parte') === 'letras' ? 'letras' : 'datos';
  turn(start);
  return [album ? back(lastList, 'Biblioteca', 'list') : back(home, artist ? artist : first.album || 'Volver'),
    whole ? albumHead(whole, { on: start, go: on => { turn(on); history.replaceState(history.state, '', `#editar?album=${album}${on === 'letras' ? '&parte=letras' : ''}`); place = location.hash; } })
      : el('h1', {}, artist ? `Editar ${artist}` : one ? list[0].video ? 'Editar vídeo' : 'Editar canción' : `Editar ${songs(list.length)}`), using(folderOf(list[0].path)), one && el('div', { className: 'row' }, playButton(sheet[0], sheet), el('span', { className: 'soft small pre' }, sheet[0].path)),
    got.left.length > 0 && el('p', { className: 'card' }, `${files(got.left.length)} no se ${got.left.length === 1 ? 'puede' : 'pueden'} editar por su formato, y se ${got.left.length === 1 ? 'queda' : 'quedan'} como ${got.left.length === 1 ? 'está' : 'están'}: ${got.left.slice(0, 5).map(p => p.split('/').pop()).join(', ')}${got.left.length > 5 ? '…' : ''}`),
    got.broken.length > 0 && brokenBlock(got.broken, `editar?${args}`), data, verses, none, bar];
}

async function changeScreen(id, args) {
  const c = await api(`edits/${id}`), goes = args.get('volver');
  const busy = ['queued', 'undoing'].includes(c.state);
  if (busy) { const mine = shown; setTimeout(() => { if (mine === shown) render(true); }, 1000); } else await poll();
  // The same change in many files is said once.
  const groups = new Map();
  const moved = c.kind === 'folder' && c.details[0], fix = moved && FIXES.includes(moved.action);
  for (const d of moved ? [] : c.details) for (const [name, [before, after]] of Object.entries(d.fields)) if (name in LABELS) {
    const text = ['cover', 'artist_image', 'lyrics'].includes(name) ? `${LABELS[name]}: ${after ? before ? 'sustituida' : 'añadida' : 'quitada'}` : put(name, before, after);
    groups.set(text, [...(groups.get(text) || []), d.path]);
  }
  return [back(goes ? '#' + goes : '#historial', goes ? 'Volver' : 'Historial'), el('h1', {}, c.title),
    el('p', { className: { failed: 'bad', done: 'good' }[c.state] || 'soft' }, EDIT_STATES[c.state] + (busy ? `… ${c.message || ''}` : '')),
    el('p', { className: 'soft small' }, `${c.user_name}, ${date(c.created)}`),
    c.reason && el('p', { className: 'bad' }, EDIT_REASONS[c.reason] || c.reason), c.message && !busy && el('p', { className: 'soft small pre' }, c.message),
    moved && el('ul', { className: 'list' }, el('li', { className: 'entry' }, el('div', {}, FOLDER_ACTIONS[c.trash && !fix ? 'trash' : moved.action],
      moved.action !== 'purge' && el('div', { className: 'soft small pre' }, moved.action === 'move' ? `De ${moved.from}\na ${moved.to}` : fix && moved.to !== '_papelera' ? `${moved.to}\nLa original está en la papelera hasta que alguien la vacíe.` : moved.action === 'suffix' ? 'Ahora terminan en .mp4. No ha cambiado nada más.' : c.trash ? `${moved.from}\nEstá en la papelera hasta que alguien la vacíe.` : moved.from || moved.to),
      moved.files > 0 && el('div', { className: 'soft small' }, files(moved.action === 'suffix' ? c.details.length : moved.files))))),
    groups.size > 0 && el('ul', { className: 'list' }, [...groups].map(([text, paths]) => el('li', { className: 'entry' },
      el('div', {}, text, el('div', { className: 'soft small pre' }, paths.length === 1 ? paths[0] : songs(paths.length)))))),
    c.until && el('p', { className: 'soft small' }, `Se puede deshacer hasta el ${date(c.until)}.`),
    c.group && el('p', {}, el('a', { href: `#conversion/${c.group}` }, 'Ver la conversión')),
    c.state === 'done' && !c.group && (c.kind === 'edit' || moved?.action === 'suffix' ? state.can_write : state.manages) && el('div', { className: 'row' }, el('button', { className: 'danger', onclick: async () => {
      if (!confirm(moved?.action === 'suffix' ? 'Los vídeos volverán a tener la extensión de antes. ¿Deshacer?' : fix ? moved.to === '_papelera' ? 'La canción volverá a su sitio. ¿Recuperarla?' : 'La original volverá a su sitio, y la que está ahora irá a la papelera. ¿Deshacer?' : moved ? 'Las carpetas volverán a estar como antes de este cambio. ¿Deshacer?' : 'Los archivos volverán a estar como antes de este cambio. ¿Deshacer?')) return;
      try { await post(`edits/${id}/undo`); } catch (e) { toast(e.message); }
      render();
    } }, c.trash && moved?.to === '_papelera' ? 'Recuperar de la papelera' : 'Deshacer este cambio'), c.reason === 'edited_since' && el('button', { onclick: async () => {
      if (!confirm('La original volverá a su sitio. La que está ahora irá a la papelera, con los cambios que se le hayan hecho. ¿Recuperar la original?')) return;
      try { await post(`edits/${id}/undo?anyway=1`); } catch (e) { toast(e.message); }
      render();
    } }, 'Recuperar la original de todos modos'))];
}

// The words of one song, in a window of their own.
function lyricsButton(title, before, query) {
  let now = before || '';
  const label = () => now ? 'Ver o cambiar' : 'Añadir';
  const node = el('button', { onclick: () => {
    const text = el('textarea', { rows: 14, value: now, 'aria-label': `Letra de ${title}` });
    const box = el('dialog', { onclose: () => { box.remove(); if (box.returnValue === 'ok') { now = text.value; node.textContent = label(); if (now !== (before || '')) touch(); } } },
      el('h2', {}, title), text, el('div', { className: 'row' }, el('button', { className: 'main', onclick: () => box.close('ok') }, 'Aceptar'),
        query && searchLyrics(query, t => { text.value = t; }), el('button', { onclick: () => box.close('') }, 'Cancelar')));
    document.body.append(box); box.showModal();
  } }, label());
  return { name: 'lyrics', node, change: () => now === (before || '') ? undefined : now };
}

// Looks for the words of a song and leaves them to be checked. Nothing is saved yet.
function searchLyrics(query, use) {
  const button = el('button', { onclick: async () => {
    button.disabled = true; button.textContent = 'Buscando…';
    try {
      const got = await patient('lyrics?' + new URLSearchParams(query), left => { button.textContent = `Esperando ${left} s…`; });
      if (got.text) use(got.text);
      toast(got.text ? `Letra ${got.synced ? 'sincronizada' : 'sin tiempos'} de ${got.service}. Compruébala antes de guardar.` : got.instrumental ? `${got.service} dice que es instrumental` : 'No se ha encontrado la letra de esta grabación');
    } catch (e) { toast(e.message); } finally { button.disabled = false; button.textContent = 'Buscar la letra'; }
  } }, 'Buscar la letra');
  return button;
}

// Asks again when the service says that it can be done. `tell` counts the seconds left.
async function patient(path, tell, alive = () => true) {
  for (let n = 0; ; n++) {
    try { return await api(path); } catch (e) {
      if (!e.body?.wait || n > 8) throw e;
      for (let left = e.body.wait + 1; left > 0; left--) {
        if (!alive()) throw e;
        tell(left); await new Promise(done => setTimeout(done, 1000));
      }
    }
  }
}

// The same for the songs of an album that have none. What has been found is kept, whatever happens to the rest.
function albumLyrics(list) {
  let left = list.filter(s => !s.fields.lyrics);
  const total = left.length, found = [], nothing = [], rows = el('ul', { className: 'list' }), note = el('p', { className: 'soft small' });
  const nameOf = s => s.fields.title || s.path.split('/').pop();
  const button = el('button', { disabled: !total, onclick: async () => {
    button.disabled = true;
    const mine = shown, failed = [], todo = left;
    let inRow = 0, why = '';
    for (const [n, s] of todo.entries()) {
      if (mine !== shown) return;
      if (inRow >= 3) { failed.push(s); continue; }  // it is down: the rest would only wait
      const at = `Buscando ${n + 1} de ${todo.length}`;
      note.textContent = `${at}…`;
      let got;
      try {
        got = await patient('lyrics?' + new URLSearchParams({ song: s.id }), sec => { note.textContent = `${at}. El servicio pide esperar: sigue en ${sec} s…`; }, () => mine === shown);
        inRow = 0;
      } catch (e) { failed.push(s); why = e.message.replace(/\.$/, ''); inRow++; continue; }
      if (!got.text) { nothing.push(nameOf(s) + (got.instrumental ? ' (instrumental)' : '')); continue; }
      const box = el('input', { type: 'checkbox', className: 'box', checked: true, onchange: touch, 'aria-label': `Guardar la letra de ${nameOf(s)}` });
      found.push({ path: s.path, name: nameOf(s), box, text: got.text }); touch();
      rows.append(el('li', { className: 'pick' }, box, el('div', {}, el('details', {}, el('summary', {}, `${nameOf(s)} (${got.synced ? 'sincronizada' : 'sin tiempos'}, ${got.service})`), el('div', { className: 'pre small' }, got.text)))));
    }
    left = failed;
    note.textContent = `${count(found.length, 'letra encontrada', 'letras encontradas')}. Se guardarán las marcadas.` + (nothing.length ? ` Sin letra: ${nothing.join(', ')}.` : '')
      + (failed.length ? ` No se ha podido preguntar por ${songs(failed.length)}: ${why}.` : '');
    button.textContent = failed.length ? `Reintentar las que faltan (${failed.length})` : 'Búsqueda terminada';
    button.disabled = !failed.length;
  } }, total ? `Buscar las letras que faltan (${total})` : 'Todas las canciones tienen letra');
  return { node: el('div', {}, el('h2', {}, 'Letras que faltan'), button, note, rows), chosen: () => found.filter(f => f.box.checked) };
}

async function correctScreen(id) {
  const mine = shown, i = await api(`imports/${id}`);
  if (i.state !== 'waiting' || !state.can_write) return [el('p', {}, 'Este álbum ya no está en espera.'), el('p', {}, el('a', { href: `#importacion/${id}` }, 'Ver cómo está'))];
  const join = v => Array.isArray(v) ? v.join('; ') || null : v;
  const boxes = ['albumartist', 'album', 'year', 'genres'].map(n => { const now = i.tracks.map(t => join(t[n]) || null); return n === 'genres' ? genreBox(now) : fieldBox(n, LABELS[n], now); });
  const names = ['disc', 'track', 'title', 'artist'], texts = await api(`imports/${id}/lyrics`);
  if (mine !== shown) return [];
  const image = el('img', { className: 'art', src: `api/imports/${id}/cover?v=${i.version}`, alt: '' });
  image.addEventListener('error', () => image.replaceWith(el('div', { className: 'art noart', 'aria-hidden': 'true' }, '♪')));
  const cover = pictureBlock({ kind: 'cover', folders: { x: '' } }, { import: id }, image, Boolean(i.cover) || i.tracks.some(t => t.has_cover));
  const rows = i.tracks.map(t => ({ stored: t.stored, boxes: names.map(n => fieldBox(n, `${LABELS[n]} de ${t.title || t.name}`,
    [(n === 'artist' && t.artists?.length > 1 ? join(t.artists) : t[n]) || null])), lyrics: !t.video && lyricsButton(t.title || t.name, texts[t.stored], { import: id, file: t.stored }) }));
  i.tracks.forEach((t, n) => { if (!t.title) rows[n].boxes[names.indexOf('title')].box.placeholder = t.name.split('/').pop(); });
  const only = i.tracks[0].video;
  editing = false;
  return [back(`#importacion/${id}`, i.title), el('h1', {}, 'Corregir los datos'), using(id),
    el('p', { className: 'soft' }, `Cambia los archivos que has subido, no la biblioteca.${only ? '' : ' Después se volverá a buscar el álbum.'}`),
    i.tracks.some(t => t.video && !t.editable) && el('p', { className: 'soft small' }, 'Dentro de algunos de estos vídeos no se puede escribir. Lo que pongas servirá para su carpeta y para la canción que se extraiga.'),
    cover.node,
    el('div', { className: 'fields' }, boxes.map(b => b.node)),
    el('div', { className: 'scroll' }, el('table', { className: 'edit correct' }, el('thead', {}, el('tr', {}, ['Disco', 'N.º', 'Título', 'Artista', 'Letra'].map(t => el('th', {}, t)))),
      el('tbody', {}, rows.map(r => el('tr', {}, r.boxes.map(b => el('td', { 'data-label': LABELS[b.name] }, b.box, b.was)), el('td', { className: 'fit', 'data-label': 'Letra' }, r.lyrics && r.lyrics.node)))))),
    el('div', { className: 'row actions' }, el('button', { className: 'main', onclick: async () => {
      try {
        const fields = gather(boxes), pic = cover.value(), each = Object.fromEntries(rows.map(r => [r.stored, gather([...r.boxes, r.lyrics].filter(Boolean))]).filter(([, v]) => Object.keys(v).length));
        if (!Object.keys(fields).length && !Object.keys(each).length && !pic) return toast('No has cambiado nada');
        await post(`imports/${id}/decide`, { action: 'correct', version: i.version, fields, each, ...(pic && { cover: { image: pic.image } }) });
        editing = false; location.hash = `#importacion/${id}`;
      } catch (e) { toast(e.message); }
    } }, only ? 'Guardar' : 'Guardar y volver a buscar'), el('a', { className: 'button', href: `#importacion/${id}` }, 'Cancelar'))];
}

// --- People ------------------------------------------------------------------------------------------------

const LEVELS = { viewer: 'Consulta', user: 'Usuario', manager: 'Administrador de la música' };

// Somebody has changed too much in a short time. It may be a mistake, or an account in other hands.
function brakeCard(b) {
  const release = drop => async () => {
    if (drop && !confirm(`Se cancelarán los ${b.queued} cambios sin hacer de ${b.name}. ¿Seguir?`)) return;
    try { await post('brakes', { person: b.person, drop }); } catch (e) { toast(e.message); }
    await poll(); render();
  };
  return el('div', { className: 'card' }, el('strong', {}, `Cambios detenidos de ${b.name}`),
    el('p', {}, `Pidió cambiar ${files(b.files)} en menos de una hora${b.gone ? `, ${b.gone} de ellos para quitarlos de la biblioteca` : ''}. Quedan ${count(b.queued, 'cambio', 'cambios')} sin hacer. Pregúntale antes de seguir. Lo ya hecho se puede deshacer en el historial.`),
    el('div', { className: 'row' }, el('button', { className: 'main', onclick: release(false) }, 'Permitir que siga'), b.queued > 0 && el('button', { className: 'danger', onclick: release(true) }, 'Cancelar lo pendiente')));
}

async function peopleBlock() {
  const all = await api('people');
  return [el('h2', {}, 'Permisos'), el('p', { className: 'soft' }, 'Aquí están quienes han entrado alguna vez. Quien llega empieza con solo consulta.'),
    ...(state.brakes || []).map(brakeCard),
    el('ul', { className: 'list' }, all.map(p => el('li', {}, el('div', { className: 'entry' },
      el('div', {}, p.name, p.level === null && !p.admin && el('span', { className: 'count', style: 'margin-left:8px' }, 'Sin decidir'), el('div', { className: 'soft small' }, `Entró el ${date(p.first)}. Última vez: ${date(p.last)}`)),
      p.admin ? el('span', { className: 'soft' }, 'Administrador de Home Assistant') : el('select', { style: 'width:auto', 'aria-label': `Nivel de ${p.name}`, onchange: async e => {
        try { await post('people', { person: p.id, level: e.target.value, before: p.level }); toast(`${p.name}: ${LEVELS[e.target.value]}`); } catch (err) { toast(err.message); }
        await poll(); render(true);
      } }, p.level === null && el('option', { value: '', selected: true, disabled: true }, 'Consulta (falta decidir)'),
      Object.entries(LEVELS).map(([v, t]) => el('option', { value: v, selected: v === p.level }, t))))))),
    el('div', { className: 'soft small' }, el('p', {}, el('strong', {}, 'Consulta: '), 'ver, buscar, escuchar canciones y ver vídeos.'),
      el('p', {}, el('strong', {}, 'Usuario: '), 'además, importar, editar, crear géneros y deshacer.'),
      el('p', {}, el('strong', {}, 'Administrador de la música: '), 'además, carpetas, papelera, sustituir álbumes, copias, y renombrar, unir o eliminar géneros.'),
      el('p', {}, 'Los administradores de Home Assistant pueden hacerlo todo, tengan el nivel que tengan. Eso se cambia en Home Assistant.'))];
}

// Says that this person has something open, and warns if somebody else has it too. Lasts while the screen does.
const folderOf = path => path.split('/').slice(0, -1).join('/') || path;
function using(what) {
  const node = el('p', { className: 'card warned warn', hidden: true }), at = () => location.hash.replace('&parte=letras', ''), hash = at();
  let timer;
  const tell = async () => {
    if (at() !== hash) { post('in-use', { what, leave: true }).catch(() => {}); clearInterval(timer); return; }
    try {
      const { others } = await post('in-use', { what });
      node.hidden = !others.length; node.textContent = `${others.join(' y ')} también lo tiene abierto. Si los dos cambiáis lo mismo, solo se guardará lo del primero.`;
    } catch { /* it is only a warning */ }
  };
  tell(); timer = setInterval(tell, 15000);
  return node;
}

// --- Copies ------------------------------------------------------------------------------------------------

const again = (states, state_) => { if (states.includes(state_)) { const mine = shown; setTimeout(() => { if (mine === shown) render(true); }, 1500); } };
const COPY_STATES = { queued: 'En cola', running: 'En marcha', done: 'Hecha', failed: 'Sin hacer' };
const RESTORE_STATES = { checking: 'Comprobando la copia', open: 'Lista para elegir', comparing: 'Comparando con la biblioteca', ready: 'Pendiente de confirmar',
  restoring: 'Restaurando', done: 'Restaurado', failed: 'Sin terminar', undoing: 'Deshaciendo', undone: 'Deshecho', rejected: 'Rechazada', expired: 'Caducada' };
const versionDate = v => new Date(`${v.slice(0, 10)}T${v.slice(11, 13)}:${v.slice(13, 15)}:${v.slice(15, 17)}`).getTime() / 1000;

async function openCopy(source) {
  try { location.hash = `#restauracion/${(await post('restores', source)).id}`; } catch (e) { toast(e.message); }
}

async function makeCopy(type, force = false) {
  try { await post('copies', { type, force }); } catch (e) { toast(e.message); }
  render();
}

async function copiesScreen(args) {
  if (!state.manages) return [el('h1', {}, 'Copias'), el('p', {}, 'Solo para administradores de la música.')];
  if (uploading) return sending();
  const path = args.get('ruta');
  if (path) return downloadScreen(path);
  const got = await api('copies'), v = got.vault, active = got.copies.find(c => ['queued', 'running'].includes(c.state));
  again(['queued', 'running'], active?.state);
  const full = el('p', { className: 'soft small' }, v && !v.error ? 'Calculando el tamaño…' : ''), parts = el('div');
  if (!active) api('copies/size').then(s => {
    full.textContent = v && !v.error ? `La biblioteca ocupa ${room(s.size)}, en ${files(s.files)}. Falta por copiar: ${room(s.pending ?? s.size)}. Hay libres ${room(v.free)}.` + ((s.pending ?? 0) > v.free ? ' No cabe.' : '') : `La biblioteca ocupa ${room(s.size)}, en ${files(s.files)}.`;
    parts.replaceChildren(partList('', s));
  }).catch(e => { full.textContent = e.message; });
  const progress = c => c.progress && c.state === 'running' ? c.type === 'light' ? `${c.progress.done} de ${c.progress.total} archivos` : `${room(c.progress.done)} de ${room(c.progress.size)}` : '';
  const file = el('input', { type: 'file', accept: '.zip', onchange: e => { const sent = upload([...e.target.files], true); render(); return sent; } });
  return [el('h1', {}, 'Copias'),
    el('p', {}, 'Una copia que está siempre conectada puede perderse a la vez que la biblioteca. Ten además otra en un disco que desconectes.'),
    el('h2', {}, 'Copia completa'),
    !v ? el('p', { className: 'soft' }, 'Para hacerla entera y programarla, elige otra carpeta de red en la configuración de la aplicación. También puedes descargarla por partes, más abajo.')
      : v.error ? el('p', { className: 'bad' }, `No se puede usar ${v.path}: ${v.error}.`)
        : el('p', { className: 'soft small' }, `En ${v.path}. ${got.days ? `Se hace sola cada ${count(got.days, 'día', 'días')}, de madrugada.` : 'Solo se hace cuando alguien la pide.'} Se conservan ${count(got.keep, 'versión', 'versiones')}.`),
    full,
    v && !v.error && el('div', { className: 'row' }, el('button', { className: 'main', disabled: Boolean(active), onclick: () => makeCopy('full') }, 'Hacer la copia completa')),
    v?.versions.length > 0 && el('ul', { className: 'list' }, v.versions.map(x => el('li', {}, el('div', { className: 'entry' }, `Copia completa, ${date(versionDate(x))}`,
      el('button', { onclick: () => openCopy({ vault: x }) }, 'Restaurar'))))),
    el('h2', {}, 'Copia ligera'), el('p', { className: 'soft small' }, 'Guarda etiquetas, carátulas y letras, sin el audio. Mientras se prepara no se puede importar ni editar.'),
    el('div', { className: 'row' }, el('button', { className: 'main', disabled: Boolean(active), onclick: () => makeCopy('light') }, 'Preparar una copia ligera')),
    el('ul', { className: 'list' }, got.copies.filter(c => c.there || c.state !== 'done').slice(0, 8).map(c => el('li', {}, el('div', { className: 'entry' },
      el('div', {}, c.title, el('div', { className: 'soft small' }, [`${c.user_name}, ${date(c.created)}`, c.size && room(c.size), progress(c)].filter(Boolean).join('. ')),
        c.message && el('div', { className: 'bad small' }, c.message), c.unchanged && el('div', { className: 'soft small' }, 'No había cambios desde la copia anterior'),
        c.unrestorable > 0 && el('div', { className: 'warn small' }, `Copiados, pero la aplicación no los podría restaurar por su nombre: ${files(c.unrestorable)}. ${c.omitted.slice(0, 5).join(', ')}`),
        !c.unrestorable && c.omitted?.length > 0 && el('div', { className: 'warn small' }, `Sin incluir, porque no se pueden leer o no se podrían restaurar: ${files(c.omitted_count || c.omitted.length)}. ${c.omitted.slice(0, 5).join(', ')}`)),
      el('div', { className: 'row' }, el('span', { className: { done: 'good', failed: 'bad' }[c.state] || 'soft' }, COPY_STATES[c.state]),
        c.ask && (state.level !== 'admin' ? el('span', { className: 'soft small' }, 'Lo tiene que confirmar un administrador de Home Assistant') : el('button', { onclick: () => { if (confirm(`${c.message}. ¿Hacer la copia de todas formas?`)) makeCopy(c.type, true); } }, 'Hacerla de todas formas')),
        c.there && el('a', { className: 'button', href: `api/copies/${c.id}/file`, download: '' }, 'Descargar'),
        c.there && el('button', { onclick: () => openCopy({ copy: c.id }) }, 'Restaurar')))))),
    el('h2', {}, 'Descargar la música'), el('p', { className: 'soft small' }, 'Para descargar solo un álbum o un artista, abre el álbum o su carpeta y pulsa «Descargar».'), parts,
    el('h2', {}, 'Restaurar una copia descargada'),
    el('div', { className: 'row' }, el('label', { className: 'button' }, 'Elegir el ZIP', file)),
    got.restores.length > 0 && [el('h2', {}, 'Restauraciones'), el('ul', { className: 'list' }, got.restores.slice(0, 8).map(j => el('li', {}, el('a', { className: 'entry', href: `#restauracion/${j.id}` },
      el('div', {}, j.title, el('div', { className: 'soft small' }, `${j.user_name}, ${date(j.created)}`)), el('span', { className: { done: 'good', failed: 'bad', rejected: 'bad', ready: 'warn' }[j.state] || 'soft' }, RESTORE_STATES[j.state])))))]].flat();
}

const partList = (path, s) => el('ul', { className: 'list' }, s.parts.map((p, n) => el('li', {}, el('div', { className: 'entry' },
  el('div', {}, s.parts.length > 1 ? `Parte ${n + 1} de ${s.parts.length}` : 'En un solo archivo', el('div', { className: 'soft small' }, `${files(p.files)}, ${room(p.size)}` + (s.parts.length > 1 ? `. De ${p.first.split('/')[0]} a ${p.last.split('/')[0]}` : ''))),
  el('a', { className: 'button', href: 'api/copies/download?' + new URLSearchParams({ path, part: n + 1, version: s.version }), download: '' }, 'Descargar')))));

async function downloadScreen(path) {
  const s = await api('copies/size?' + new URLSearchParams({ path }));
  return [back('#copias', 'Copias'), el('h1', {}, 'Descargar'), el('p', { className: 'pre' }, path),
    s.files ? partList(path, s) : el('p', { className: 'soft' }, 'La carpeta está vacía.'),
    el('p', { className: 'soft small' }, 'Es un ZIP con los archivos tal como están. Si la descarga se corta, el ZIP no se podrá abrir: repítela.')];
}

async function restoreScreen(id) {
  if (!state.manages) return [el('h1', {}, 'Restaurar'), el('p', {}, 'Solo para administradores de la música.')];
  const j = await api(`restores/${id}`), light = j.kind === 'ligera', send = async (what, body) => {
    try { await post(`restores/${id}/${what}`, body); } catch (e) { toast(e.message); }
    render();
  };
  const busy = ['checking', 'comparing', 'restoring', 'undoing'].includes(j.state);
  again([j.state], busy ? j.state : null);
  if (!busy) await poll();
  const p = j.progress, out = [back('#copias', 'Copias'), el('h1', {}, j.title),
    el('p', { className: { done: 'good', failed: 'bad', rejected: 'bad' }[j.state] || 'soft' }, RESTORE_STATES[j.state] + (busy ? '…' : '') + (busy && p ? ` ${p.done}${p.total ? ` de ${p.total} partes` : ' archivos'}` : '')),
    j.message && el('p', { className: busy ? 'warn' : 'bad' }, j.message),
    el('p', { className: 'soft small' }, [`${j.user_name}, ${date(j.created)}`, j.made && `Copia hecha el ${date(j.made)}`, j.scope, { covers: 'Solo las carátulas', lyrics: 'Solo las letras' }[j.only]].filter(Boolean).join('. '))];
  if (j.ignored?.length) out.push(el('p', { className: 'warn small' }, `No se restauran, por su tipo: ${j.ignored.join(', ')}`));
  if (j.state === 'open' || j.state === 'ready' || j.state === 'failed') out.push(await chooseScope(id, j, light, send));
  if (j.state === 'ready') {
    const f = j.found, list = (name, title, kind = '') => f[name].files > 0 && el('details', {}, el('summary', { className: kind }, `${title}: ${files(f[name].files)}${f[name].size ? `, ${room(f[name].size)}` : ''}`),
      el('div', { className: 'soft small pre' }, f[name].list.join('\n') + (f[name].files > f[name].list.length ? '\n…' : '')));
    const changes = el('input', { type: 'checkbox', onchange: () => draw() }), damaged = el('input', { type: 'checkbox', onchange: () => draw() });
    const total = () => f.add.files + (changes.checked ? f.change.files : 0);
    const go = el('button', { className: 'main', onclick: () => {
      if (confirm(`Se añadirán ${files(f.add.files)}${changes.checked ? ` y se cambiarán ${files(f.change.files)} que ahora son distintos` : ''}. No se borrará nada. ¿Restaurar?`)) send('start', { changes: changes.checked, total: total(), damaged: damaged.checked });
    } });
    const draw = () => { go.textContent = total() ? `Restaurar ${files(total())}` : 'No hay nada que restaurar'; go.disabled = !total() || f.damaged.files > 0 && !damaged.checked; };
    draw();
    out.push(el('h2', {}, 'Qué va a pasar'), list('damaged', 'Dañados o perdidos en la copia', 'bad'), list('add', 'Se añadirán'), list('change', 'Están, pero son distintos', 'warn'),
      list('same', 'Ya están igual'), list('missing', light ? 'No están en la biblioteca, y esta copia no tiene su audio' : 'No se pueden poner: hay otra cosa en su sitio'), list('doubtful', 'Hay varias con el mismo audio y no se sabe cuál es. No se tocarán', 'warn'),
      f.renamed.length > 0 && el('details', {}, el('summary', {}, 'Reconocidas aunque tengan otro nombre'), el('div', { className: 'soft small pre' }, f.renamed.map(([a, b]) => `${a}\n  ahora: ${b}`).join('\n'))),
      f.change.files > 0 && el('label', { className: 'check' }, changes, `Cambiar también los que son distintos (${f.change.files}). Se podrá deshacer.`),
      f.damaged.files > 0 && el('label', { className: 'check' }, damaged, 'Restaurar lo demás, aunque falten los archivos dañados'),
      !light && f.add.files > 0 && el('p', { className: 'soft small' }, 'Si has movido o renombrado carpetas después de hacer la copia, volverán a aparecer también con su nombre anterior.'),
      el('div', { className: 'row actions' }, go, el('button', { onclick: async () => { await send('discard'); location.hash = '#copias'; } }, 'Cancelar')));
  }
  if (j.state === 'done' && j.found) out.push(el('p', {}, `Añadidos: ${j.found.add.files}. Cambiados: ${j.changes ? j.found.change.files : 0}. Ya estaban igual: ${j.found.same.files}.`));
  const bad = (j.parts || []).filter(x => x.state === 'failed' && x.reason !== 'nothing' || x.state === 'done' && x.reason);
  if (bad.length) out.push(el('h2', {}, 'Partes con problemas'), el('ul', { className: 'list' }, bad.map(x => el('li', { className: 'entry' }, el('div', {}, x.title, el('div', { className: 'bad small' }, [EDIT_REASONS[x.reason] || x.reason, x.message].filter(Boolean).join(' ')))))));
  if (j.undoable && ['done', 'failed'].includes(j.state)) out.push(el('div', { className: 'row' }, el('button', { className: 'danger', onclick: () => {
    if (confirm('Saldrá de la biblioteca lo que se añadió y volverá a estar como antes lo que se cambió. ¿Deshacer la restauración?')) send('undo');
  } }, 'Deshacer la restauración')));
  return out;
}

async function chooseScope(id, j, light, send) {
  let all;
  try { all = await api(`restores/${id}/contents`); } catch (e) { return el('p', { className: 'soft' }, e.message); }
  const search = el('input', { type: 'search', placeholder: 'Buscar un artista o un álbum', 'aria-label': 'Buscar un artista o un álbum' }), found = el('ul', { className: 'list' });
  const only = el('select', { 'aria-label': 'Qué se restaura' }, [['', 'Etiquetas, carátulas y letras'], ['covers', 'Solo las carátulas'], ['lyrics', 'Solo las letras']].map(([v, t]) => el('option', { value: v, selected: v === (j.only || '') }, t)));
  const go = scope => send('compare', { scope, only: light && only.value || null });
  const draw = () => { const q = search.value.trim().toLowerCase(); found.replaceChildren(...(q ? all.filter(x => x.path.toLowerCase().includes(q)).slice(0, 30) : []).map(x => el('li', {}, el('div', { className: 'entry' }, el('div', { className: 'pre' }, x.path, el('div', { className: 'soft small' }, files(x.files))), el('button', { onclick: () => go(x.path) }, 'Comparar'))))); };
  search.addEventListener('input', draw);
  return el(j.state === 'open' ? 'div' : 'details', {}, j.state !== 'open' && el('summary', {}, 'Elegir otra parte de la copia'), el('p', { className: 'soft' }, 'Primero se compara con la biblioteca. No cambia nada hasta que lo confirmes.'),
    light && el('div', { className: 'row' }, only), el('div', { className: 'row' }, el('button', { className: j.state === 'open' ? 'main' : '', onclick: () => go('') }, 'Comparar toda la copia')), search, found);
}

// --- Folders and trash ----------------------------------------------------------------------------------

const files = n => count(n, 'archivo', 'archivos');
const room = b => b < 1048576 ? `${Math.ceil(b / 1024)} KB` : b < 1073741824 ? `${Math.round(b / 1048576)} MB` : `${(b / 1073741824).toFixed(1).replace('.0', '').replace('.', ',')} GB`;
const folderLink = path => '#carpetas?' + new URLSearchParams({ ruta: path });
const inside = (folder, name) => folder ? `${folder}/${name}` : name;
const FOLDER_ACTIONS = { create: 'Carpeta nueva', move: 'Carpeta movida', delete: 'Carpeta vacía borrada', trash: 'Carpeta llevada a la papelera', purge: 'Borrado de la papelera, para siempre', suffix: 'Extensión cambiada', repair: 'Canción reparada', swap: 'Canción sustituida por otra copia', bin: 'Canción llevada a la papelera' };
const FIXES = ['repair', 'swap', 'bin']; // of one song: what was there is in the trash
const PLAYLISTS = 'Music Assistant dejará de encontrar estas canciones en las listas de reproducción donde estén: habrá que volver a añadirlas.';
const MOVED = 'En Music Assistant se conservan los favoritos, y las listas de reproducción donde estén estas canciones se pondrán al día solas unos minutos después.';

// A window with some buttons. Resolves to what the chosen one gives, or null.
function ask(title, body, ...buttons) {
  return new Promise(done => {
    let answer = null;
    const box = el('dialog', { onclose: () => { box.remove(); done(answer); } }, el('h2', {}, title), body,
      el('div', { className: 'row' }, buttons.map(([text, value, kind]) => el('button', { className: kind || '', onclick: () => { answer = value(); if (answer !== undefined) box.close(); } }, text)),
        el('button', { onclick: () => box.close() }, 'Cancelar')));
    document.body.append(box); box.showModal();
  });
}

function askName(title, value, button) {
  const input = el('input', { type: 'text', value, 'aria-label': 'Nombre de la carpeta' });
  input.addEventListener('keydown', e => { if (e.key === 'Enter') input.closest('dialog').querySelector('button.main').click(); });
  return ask(title, input, [button, () => input.value.trim() || undefined, 'main']);
}

// Walk through the folders to choose one.
function askPlace(title, moving) {
  let at = moving.split('/').slice(0, -1).join('/');
  const body = el('div'), draw = async () => {
    try {
      const got = await api('folders?' + new URLSearchParams({ path: at }));
      body.replaceChildren(el('p', { className: 'crumbs' }, el('strong', {}, at || 'Biblioteca')), el('ul', { className: 'list' },
        at && el('li', {}, el('button', { onclick: () => { at = at.split('/').slice(0, -1).join('/'); draw(); } }, 'Subir un nivel')),
        got.folders.filter(f => inside(at, f) !== moving).map(f => el('li', {}, el('button', { onclick: () => { at = inside(at, f); draw(); } }, folderItem(f, {}))))));
    } catch (e) { body.replaceChildren(el('p', { className: 'bad' }, e.message)); }
  };
  draw();
  return ask(title, body, ['Mover aquí', () => ({ at }), 'main']);
}

// Shows what is going to happen, and asks for it if the person agrees.
async function changeFolder(action, path, to, back) {
  try {
    const seen = await api('folders/look?' + new URLSearchParams({ action, path, ...(to !== undefined && { to }) }));
    const what = seen.files ? [files(seen.files), seen.albums && `${count(seen.albums, 'álbum', 'álbumes')}, ${songs(seen.songs)}`, room(seen.size)].filter(Boolean).join('. ') : 'La carpeta está vacía';
    const trash = action === 'delete' && seen.files > 0;
    if (action !== 'create' && !await ask(trash ? '¿Llevar a la papelera?' : action === 'delete' ? '¿Borrar la carpeta vacía?' : 'Esto es lo que se va a mover',
      el('div', {}, el('p', { className: 'pre' }, action === 'move' ? `De: ${path}\nA: ${to}` : path), el('p', {}, `${what}.`),
        trash && el('p', {}, 'Podrás recuperarla en Carpetas > Papelera, mientras nadie la vacíe. En Music Assistant se perderán sus favoritos, aunque la recuperes.'),
        seen.songs > 0 && (action === 'move' && state.ma_on && !state.ma?.error ? el('p', { className: 'soft' }, MOVED) : el('p', { className: 'warn' }, PLAYLISTS + (action === 'move' ? ' Los favoritos se conservan.' : ''))),
        action === 'move' && seen.songs > 0 && el('p', { className: 'soft small' }, 'Las etiquetas no cambian. Para corregir el nombre de un artista o de un álbum en Music Assistant, edita sus datos.')),
      [trash ? 'Llevar a la papelera' : action === 'delete' ? 'Borrar' : 'Mover', () => true, action === 'delete' ? 'danger' : 'main'])) return;
    const body = { action, path, version: seen.version, ...(to !== undefined && { to }) };
    const made = await twice(confirmed => post('folders', { ...body, ...confirmed }), n => `Son ${files(n)}. ¿Seguro que quieres seguir?`);
    if (made) location.hash = `#cambio/${made.id}?` + new URLSearchParams({ volver: back.slice(1) });
  } catch (e) { toast(e.message); }
}

// Many files need saying yes again.
async function twice(send, question) {
  try { return await send({}); } catch (e) {
    if (!e.body?.confirm) throw e;
    return confirm(question(e.body.confirm)) ? send({ confirmed: e.body.confirm }) : null;
  }
}

async function folderScreen(args) {
  if (!state.manages) return [el('h1', {}, 'Carpetas'), el('p', {}, 'Solo para administradores de la música.')];
  const path = args.get('ruta') || '', got = await api('folders?' + new URLSearchParams({ path })), parts = path ? path.split('/') : [];
  const up = folderLink(parts.slice(0, -1).join('/')), name = parts.at(-1);
  const fresh = async () => { const n = await askName('Carpeta nueva', '', 'Crear'); if (n) changeFolder('create', inside(path, n), undefined, folderLink(path)); };
  return [el('p', { className: 'crumbs' }, path && el('a', { href: '#carpetas' }, 'Biblioteca'), parts.slice(0, -1).map((p, n) => [' / ', el('a', { href: folderLink(parts.slice(0, n + 1).join('/')) }, p)]).flat()),
    el('h1', {}, name || 'Carpetas de la biblioteca'),
    !path && el('p', { className: 'soft' }, 'Mover o renombrar una carpeta no cambia los datos de las canciones.'),
    el('div', { className: 'row' }, el('button', { onclick: fresh }, 'Carpeta nueva'),
      path && [el('button', { onclick: async () => { const n = await askName('Cambiar el nombre', name, 'Continuar'); if (n) changeFolder('move', path, inside(parts.slice(0, -1).join('/'), n), up); } }, 'Cambiar el nombre'),
        el('button', { onclick: async () => { const to = await askPlace(`Mover «${name}»`, path); if (to) changeFolder('move', path, inside(to.at, name), up); } }, 'Mover'),
        el('button', { className: 'danger', onclick: () => changeFolder('delete', path, undefined, up) }, got.folders.length || got.files.length ? 'A la papelera' : 'Borrar')],
      path && el('a', { className: 'button', href: '#copias?' + new URLSearchParams({ ruta: path }) }, 'Descargar'),
      ),
    el('ul', { className: 'list' }, got.folders.map(f => el('li', {}, folderItem(f, { href: folderLink(inside(path, f)) }))),
      got.files.map(f => el('li', {}, fileItem(f, got.videos.includes(f)))),
      !path && el('li', {}, el('a', { className: 'item', href: '#papelera' }, icon('trash'), el('div', {}, 'Papelera', el('div', { className: 'soft small' }, 'Lo que se ha borrado. Desde aquí se recupera')),
        el('span', { className: 'next', ariaHidden: 'true' }, '›')))),
    !got.folders.length && !got.files.length && el('p', { className: 'soft' }, 'Está vacía.')];
}

// The licence of this application and of what it uses. The same is said in LICENCIAS.md.
const PARTS = [['Letra IBM Plex Sans', 'OFL 1.1'], ['beets, mediafile, attrs, platformdirs, urllib3, PyYAML y otras', 'MIT'], ['aiohttp, requests, yarl y otras', 'Apache 2.0'], ['mutagen, Unidecode', 'GPL 2 o posterior'],
  ['ffmpeg, de Ubuntu', 'GPL 2 o posterior'], ['certifi', 'MPL 2.0'], ['numpy, lap, idna', 'BSD'], ['Python, typing_extensions, aiohappyeyeballs', 'PSF 2.0']];
function aboutScreen() {
  return [el('img', { className: 'about', src: 'static/icon.svg', alt: '' }), el('h1', {}, 'Gestor de biblioteca musical'), el('p', { className: 'soft' }, `Versión ${state.version || ''}, experimental`),
    el('h2', {}, 'Licencia'), el('p', {}, 'Copyright (C) 2026, los autores de Gestor de biblioteca musical.'),
    el('p', {}, 'Es software libre. Puedes usarlo, estudiarlo, modificarlo y compartirlo según la Licencia Pública General Affero de GNU (AGPL), versión 3 o cualquier versión posterior.'),
    el('p', {}, 'Si distribuyes una versión modificada, o dejas que otras personas la usen por la red, tienes que ofrecerles su código con esta misma licencia.'),
    el('p', {}, 'Se ofrece sin ninguna garantía, ni siquiera la de que sirva para un fin concreto.'),
    el('div', { className: 'row' }, el('a', { className: 'button', href: 'license', target: '_blank', rel: 'noreferrer' }, 'Leer la licencia, en inglés'), el('a', { className: 'button', href: 'source', download: '' }, 'Descargar el código de esta versión')),
    el('h2', {}, 'Programas de otros que utiliza'), el('p', { className: 'soft small' }, 'Cada uno conserva su licencia. Todas se pueden combinar con la AGPL 3.'),
    el('table', {}, PARTS.map(([what, how]) => el('tr', {}, el('td', {}, what), el('td', {}, how)))),
    el('p', { className: 'soft small' }, 'Los datos de los discos vienen de MusicBrainz, las carátulas de Cover Art Archive y las letras de LRCLIB. Si un administrador lo activa, también hay carátulas de fanart.tv, que suben sus usuarios. Los derechos son de sus autores.'),
    el('p', { className: 'soft small' }, 'Es un proyecto independiente, sin relación con Home Assistant, Music Assistant ni esos servicios.')];
}

async function trashScreen() {
  if (!state.manages) return [el('h1', {}, 'Papelera'), el('p', {}, 'Solo para administradores de la música.')];
  const all = await api('trash'), total = all.reduce((n, t) => n + t.size, 0);
  const empty = async some => {
    const n = some.reduce((sum, t) => sum + t.files, 0);
    if (!await ask('¿Borrar para siempre?', el('div', {}, el('p', { className: 'pre' }, some.length === 1 ? some[0].title : `Todo lo que hay en la papelera: ${count(some.length, 'elemento', 'elementos')}`),
      el('p', {}, `${files(n)}, ${room(some.reduce((sum, t) => sum + t.size, 0))}.`), el('p', { className: 'bad' }, 'Es lo único que esta aplicación no puede deshacer.')), ['Borrar para siempre', () => true, 'danger'])) return;
    try { location.hash = `#cambio/${(await post('trash/empty', { entries: some.map(t => t.entry), files: n })).id}?volver=papelera`; } catch (e) { toast(e.message); render(); }
  };
  const recover = async t => {
    if (!confirm(`«${t.title}» volverá a su sitio en la biblioteca.${t.replaced ? ' La que está ahora en su lugar irá a la papelera.' : ''} ¿Recuperar?`)) return;
    try { await post(`edits/${t.edit}/undo`); location.hash = `#cambio/${t.edit}?volver=papelera`; } catch (e) { toast(e.message); render(); }
  };
  return [back('#carpetas', 'Carpetas'), el('h1', {}, 'Papelera'),
    el('p', { className: 'soft' }, all.length ? `Lo borrado sigue aquí hasta que alguien lo borre para siempre: no se vacía sola. Al recuperarlo vuelve a su sitio. Durante los primeros 7 días, solo un administrador de Home Assistant puede borrarlo para siempre. Ocupa ${room(total)}.` : 'Está vacía. Aquí aparecerá lo que borres en Carpetas, y podrás recuperarlo.'),
    el('ul', { className: 'list' }, all.map(t => el('li', {}, el('div', { className: 'entry' },
      el('div', { className: 'item' }, icon('folder'), el('div', {}, t.title, el('div', { className: 'soft small' }, [`${files(t.files)}, ${room(t.size)}`, t.user_name && `${t.user_name}, ${date(t.at)}`].filter(Boolean).join('. ')),
        !t.edit && el('div', { className: 'soft small' }, t.returned ? 'Es la copia que se quitó al deshacer una reparación o una sustitución.' : 'No lo ha borrado esta aplicación, así que no sabe dónde estaba. Se puede recuperar desde el NAS.'))),
      el('div', { className: 'row' }, t.edit && el('button', { className: 'main', onclick: () => recover(t) }, 'Recuperar'), (!t.recent || state.level === 'admin') && el('button', { className: 'danger', onclick: () => empty([t]) }, 'Borrar para siempre'))),
      t.files > 0 && el('details', { className: 'small' }, el('summary', {}, 'Ver qué contiene'), tree(t.list), t.files > t.list.length && el('p', { className: 'soft' }, `Y ${files(t.files - t.list.length)} más.`))))),
    all.length > 1 && el('div', { className: 'row' }, el('button', { className: 'danger', onclick: () => empty(all) }, 'Vaciar la papelera'))];
}

// --- What it takes on the disk of Home Assistant ----------------------------------------------------------------

async function spaceScreen() {
  if (!state.manages) return [el('h1', {}, 'Espacio'), el('p', {}, 'Solo para administradores de la música.')];
  const s = await api('space'), row = (name, size, more) => el('tr', {}, el('td', {}, name, more && el('div', { className: 'soft small' }, more)), el('td', { className: 'num' }, room(size)));
  const table = rows => el('div', { className: 'scroll' }, el('table', {}, el('tbody', {}, rows)));
  return [el('h1', {}, 'Espacio en Home Assistant'), el('p', { className: 'soft' }, 'Lo que ocupa esta aplicación en el disco de Home Assistant. La biblioteca y la papelera no cuentan: están en la carpeta de la biblioteca.'),
    el('p', { className: s.free < s.low ? 'card warned' : 'card' }, el('strong', {}, `Quedan libres ${room(s.free)}`), ` de ${room(s.disk)}. La aplicación ocupa ${room(s.total)}. `,
      s.free < s.reserved ? `Con menos de ${room(s.reserved)} no se importa ni se edita nada.` : s.free < s.low ? `Queda poco: con menos de ${room(s.reserved)} se dejará de importar y editar.` : `Siempre se deja libre ${room(s.reserved)}.`),
    table([row('Álbumes en espera', s.parts.waiting, ['Se borran al importarlos o descartarlos. ', el('a', { href: '#importaciones' }, 'Revisar')]), row('Datos para deshacer cambios', s.parts.undo, `Etiquetas, letras y carátulas anteriores. Se borran a los ${state.undo?.days} días.`),
      row('Copias preparadas y restauraciones', s.parts.copies, 'Se borran solas al caducar.'), s.parts.repairs > 0 && row('Reparaciones sin decidir', s.parts.repairs, 'Se borran solas en un día.'), row('Índice e historial', s.parts.index), row('Temporales y otros', s.parts.rest)]),
    s.people.length > 0 && [el('h2', {}, 'En espera, por persona'), table(s.people.map(p => row(p.name, p.size, count(p.count, 'álbum', 'álbumes'))))]].flat();
}

// --- Settings: only an administrator of Home Assistant ----------------------------------------------------------

const KINDS = { metadata: ['Información de los discos', 'Si la coincidencia es clara, se importa sin preguntar.'],
  covers: ['Carátulas', 'Al importar se usa la primera que aparezca, en este orden. Al buscar a mano se ven las de todos.'],
  lyrics: ['Letras', 'Se prefieren las sincronizadas.'] };
const ABOUT = {
  musicbrainz: 'Dice exactamente qué edición es. Sin él, los álbumes quedan en espera.',
  coverartarchive: 'Imágenes de la edición exacta.', fanarttv: 'Imágenes del álbum, sin distinguir la edición. Las recién subidas tardan unos 2 días en aparecer. Necesita una clave personal, que es gratuita.',
  lrclib: 'Letras sincronizadas, comprobadas por duración.' };
// What somebody has to know before using them. Read by a person: see READ in services.py.
const TERMS = {
  fanarttv: { sends: 'El identificador del álbum en MusicBrainz. Nunca el audio.',
    points: ['Las imágenes las suben sus usuarios y los derechos son de sus dueños. fanart.tv no los concede: asegúrate de que puedes usarlas.',
      'El uso comercial tiene condiciones aparte.', 'La clave es tuya. Mantén al día el correo de tu cuenta: es donde te avisan si hay algún problema.',
      'Solo se piden las carátulas que hacen falta. fanart.tv puede anular la clave sin avisar.'],
    links: [['Normas de la API de fanart.tv', 'https://fanart.tv/get-an-api-key/'], ['Condiciones de fanart.tv', 'https://fanart.tv/terms-and-conditions/']] } };
const KEY_PAGES = { fanarttv: 'https://fanart.tv/get-an-api-key/' };
const outside = (href, text) => el('a', { href, target: '_blank', rel: 'noreferrer' }, text);
async function acceptTerms(s) {
  const t = TERMS[s.id], body = el('div', {}, el('p', {}, el('strong', {}, 'Qué se envía: '), t.sends), el('ul', {}, t.points.map(p => el('li', {}, p))),
    el('ul', {}, t.links.map(([text, href]) => el('li', {}, outside(href, text)))),
    el('p', { className: 'soft small' }, `Es un resumen, revisado el ${s.terms.split('-').reverse().join('-')}. Lo que vale es el texto de sus páginas, que puede cambiar.`));
  if (!await ask(`Condiciones de ${s.name}`, body, ['Las he leído y las acepto', () => true, 'main'])) return false;
  try { await post('services/accept', { service: s.id, read: s.terms }); return true; } catch (e) { toast(e.message); return false; }
}

async function settingsScreen() {
  if (state.level !== 'admin') return [el('h1', {}, 'Configuración'), el('p', {}, 'Solo para administradores de Home Assistant.')];
  const [people, got] = await Promise.all([peopleBlock(), api('services')]);
  const all = Object.values(got.services).flat();
  const save = async change => {
    const body = { on: Object.fromEntries(all.map(s => [s.id, s.on])), order: Object.fromEntries(Object.entries(got.services).map(([k, v]) => [k, v.map(s => s.id)])), find: got.find };
    change(body);
    try { await post('services', body); await poll(); } catch (e) { toast(e.message); }
    render(true);
  };
  const keyOf = s => {
    const box = el('input', { type: 'password', autocomplete: 'off', placeholder: s.has_key ? 'Clave guardada. Escribe otra para cambiarla' : 'Clave', 'aria-label': `Clave de ${s.name}` });
    const send = async key => { try { await post('services/key', { service: s.id, key }); toast(key ? 'Clave guardada. No se volverá a mostrar' : 'Clave eliminada'); render(true); } catch (e) { toast(e.message); } };
    return el('div', { className: 'row' }, KEY_PAGES[s.id] && outside(KEY_PAGES[s.id], 'Conseguir mi clave personal'), box, el('button', { onclick: () => box.value.trim() && send(box.value.trim()) }, 'Guardar la clave'),
      s.has_key && el('button', { className: 'danger', onclick: () => confirm(`Se borrará la clave de ${s.name} y dejará de usarse. ¿Seguir?`) && send(null) }, 'Borrar la clave'));
  };
  const card = (s, n, list, kind) => {
    const result = el('span', { className: 'small', role: 'status' });
    const move = by => save(body => { const o = body.order[kind]; [o[n], o[n + by]] = [o[n + by], o[n]]; });
    const check = el('button', { onclick: async () => {
      if (s.terms && !s.accepted && !s.on) { if (!await acceptTerms(s)) return; s.accepted = true; }
      check.disabled = true; result.className = 'small soft'; result.textContent = 'Comprobando…';
      try { const r = await post('services/check', { service: s.id }); result.className = `small ${r.ok ? 'good' : 'bad'}`; result.textContent = r.ok ? 'Responde bien' : r.why; }
      catch (e) { result.className = 'small bad'; result.textContent = e.message; }
      check.disabled = false;
    } }, 'Comprobar');
    return el('div', { className: 'card' }, el('div', { className: 'service' },
      el('label', { className: 'check' }, el('input', { type: 'checkbox', checked: s.on, disabled: s.needs_key && !s.has_key && !s.on, onchange: async e => { const on = e.target.checked; if (on && !s.accepted && !await acceptTerms(s)) { e.target.checked = false; return; } save(body => { body.on[s.id] = on; }); } }), el('strong', {}, list.length > 1 ? `${n + 1}. ${s.name}` : s.name)),
      el('div', { className: 'row' }, list.length > 1 && [el('button', { disabled: n === 0, 'aria-label': `Subir ${s.name}`, onclick: () => move(-1) }, 'Subir'), el('button', { disabled: n === list.length - 1, 'aria-label': `Bajar ${s.name}`, onclick: () => move(1) }, 'Bajar')], check)),
      result, el('p', { className: 'soft small' }, ABOUT[s.id]), s.terms && el('p', { className: 'small' }, TERMS[s.id].links.flatMap(([text, href], n) => [n > 0 && '. ', outside(href, text)])),
      s.on && !s.accepted && el('p', { className: 'warn small' }, 'Sigue funcionando, pero falta que leas y aceptes sus condiciones. ', el('button', { onclick: async () => { if (await acceptTerms(s)) { await poll(); render(true); } } }, 'Leer y aceptar')), s.needs_key && keyOf(s));
  };
  const find = (name, text) => el('label', { className: 'check' }, el('input', { type: 'checkbox', checked: got.find[name], onchange: e => save(body => { body.find = { ...got.find, [name]: e.target.checked }; }) }), text);
  return [el('h1', {}, 'Configuración'), people,
    el('h2', {}, 'Carpeta de la biblioteca'), el('p', { className: 'pre' }, got.library),
    el('p', { className: 'soft small' }, 'Por seguridad, solo se cambia en Home Assistant: Ajustes, Aplicaciones, esta aplicación, pestaña Configuración.'),
    el('h2', {}, 'Buscar al importar'), find('covers', 'La carátula, si el álbum no la trae'), find('lyrics', 'Las letras que falten'),
    Object.entries(KINDS).map(([kind, [title, text]]) => [el('h2', {}, title), el('p', { className: 'soft small' }, text), got.services[kind].map((s, n, list) => card(s, n, list, kind))]),
    el('p', { className: 'soft small' }, 'A estos servicios solo se envían nombres, duraciones e identificadores: nunca el audio. Las claves no se muestran ni se escriben en el registro, pero sí van en las copias de seguridad de Home Assistant.')].flat(3);
}

// --- Listening and watching: only what is asked, in this browser. Many cannot play some formats ----------------

// What begins with a bar is not in the library: it is the copy of a song that somebody is mending.
const heard = path => path[0] === '/' ? `api${path}` : 'api/listen?' + new URLSearchParams({ path });
const audio = $('player').querySelector('audio');
let list = [], at = -1; // what is being listened to, and what goes around it
function play(songs, n) {
  if (!songs[n]) return stopPlaying();
  list = songs; at = n;
  const s = list[n];
  audio.src = heard(s.path);
  audio.play().catch(e => { if (e.name === 'NotAllowedError' || list[at] !== s) return; if (e.name !== 'AbortError') { toast('No se puede escuchar: este navegador no reproduce ese formato, o el archivo ya no está'); stopPlaying(); } });
  $('playing').replaceChildren(s.id ? el('a', { href: `#album/${s.id}` }, s.title) : el('strong', {}, s.title), el('div', { className: 'soft small' }, [s.artist, s.album].filter(Boolean).join(' · ')));
  $('sleeve').replaceChildren(s.id ? art(s) : el('div', { className: 'art noart', 'aria-hidden': 'true' }, '♪'));
  if (navigator.mediaSession) navigator.mediaSession.metadata = new MediaMetadata({ title: s.title, artist: s.artist || '', album: s.album || '' });
  showPlaying();
}
function stopPlaying() { list = []; at = -1; audio.pause(); audio.removeAttribute('src'); audio.load(); showPlaying(); }
// The button of what is playing says so, whatever screen it is in.
function showPlaying() {
  const now = list[at]?.path;
  $('player').hidden = !now; $('toggle').replaceChildren(icon(audio.paused ? 'play' : 'pause')); $('toggle').setAttribute('aria-label', audio.paused ? 'Seguir' : 'Pausar');
  document.body.style.setProperty('--under', `${$('player').offsetHeight}px`);
  $('before').disabled = at <= 0; $('after').disabled = at >= list.length - 1;
  for (const b of document.querySelectorAll('button.listen')) {
    const on = b.dataset.path === now;
    b.classList.toggle('on', on); b.setAttribute('aria-label', `${on && !audio.paused ? 'Pausar' : 'Escuchar'} ${b.dataset.title}`); b.replaceChildren(icon(on && !audio.paused ? 'pause' : 'play'));
  }
}
const toggle = () => audio.paused ? audio.play().catch(() => {}) : audio.pause();
for (const [id, name] of [['before', 'before'], ['after', 'after'], ['shut', 'close']]) $(id).append(icon(name));
$('toggle').addEventListener('click', toggle);
let seeking = false;
function drawTime() {
  const all = Number.isFinite(audio.duration) ? audio.duration : 0;
  if (!seeking) $('seek').value = all ? audio.currentTime / all : 0;
  $('seek').disabled = !all; $('seek').setAttribute('aria-valuetext', `${time(audio.currentTime) || '0:00'} de ${time(all)}`);
  $('now').textContent = time(audio.currentTime) || '0:00'; $('whole').textContent = time(all);
}
for (const event of ['timeupdate', 'durationchange', 'emptied']) audio.addEventListener(event, drawTime);
for (const event of ['play', 'pause']) audio.addEventListener(event, () => showPlaying());
$('seek').addEventListener('input', () => { seeking = true; }); $('seek').addEventListener('change', () => { seeking = false; if (Number.isFinite(audio.duration)) audio.currentTime = $('seek').value * audio.duration; });
$('volume').addEventListener('input', () => { audio.volume = $('volume').value; });
$('before').addEventListener('click', () => play(list, at - 1)); $('after').addEventListener('click', () => play(list, at + 1)); $('shut').addEventListener('click', stopPlaying);
audio.addEventListener('ended', () => at < list.length - 1 ? play(list, at + 1) : stopPlaying());
for (const [name, by] of [['previoustrack', -1], ['nexttrack', 1]]) navigator.mediaSession?.setActionHandler(name, () => list[at + by] && play(list, at + by));

function listenButton(path, songs = [{ path, title: path.split('/').pop() }]) {
  const n = songs.findIndex(s => s.path === path), button = el('button', { className: 'listen round', onclick: () => list[at]?.path === path ? toggle() : play(songs, n) }, icon('play'));
  button.dataset.path = path; button.dataset.title = songs[n].title; button.setAttribute('aria-label', `Escuchar ${songs[n].title}`);
  return button;
}
function watchButton(path, title) {
  return el('button', { className: 'round', 'aria-label': `Ver ${title}`, title: 'Ver el vídeo', onclick: () => {
    audio.pause();
    const note = el('p', { className: 'soft small', role: 'status' });
    const video = el('video', { controls: true, autoplay: true, playsInline: true, src: heard(path), onerror: () => {
      note.className = 'warn'; note.textContent = 'No se puede ver aquí: este navegador no reproduce ese formato, o el archivo ya no está. El vídeo no tiene por qué estar mal: puedes abrirlo con otro programa.';
    } });
    const box = el('dialog', { className: 'wide', onclose: () => { video.pause(); video.removeAttribute('src'); video.load(); box.remove(); } },
      el('h2', {}, title), video, note, el('div', { className: 'row' }, el('button', { onclick: () => box.close('') }, 'Cerrar')));
    document.body.append(box); box.showModal();
  } }, icon('play'));
}
// Music Assistant only has as songs these videos.
const IN_PLAYERS = /\.(mp4|mpe?g|ts|m2ts)$/i;
function shareButton(kind, one, title, small) {
  const button = el('button', { className: small ? 'round' : '', title: small ? 'Compartir' : '', onclick: () => shareIt(kind, one, title) }, icon('share'), !small && 'Compartir');
  button.setAttribute('aria-label', `Compartir ${title}`);
  return button;
}
async function shareIt(kind, { id, mark }, title) {
  const body = el('div', { role: 'status' }, el('p', { className: 'soft' }, 'Buscando en Music Assistant…'));
  const box = el('dialog', { onclose: () => box.remove() }, el('h2', {}, `Compartir «${title}»`), body, el('div', { className: 'row' }, el('button', { onclick: () => box.close() }, 'Cerrar')));
  document.body.append(box); box.showModal();
  let url, missing;
  try { ({ url, missing } = await api(`${kind}/${id}/share?` + new URLSearchParams({ mark }))); } catch (e) { body.replaceChildren(el('p', { className: 'bad' }, e.message)); return; }
  const text = el('input', { type: 'text', readOnly: true, value: url, 'aria-label': 'Enlace', onfocus: () => text.select() });
  const copied = el('p', { className: 'small', role: 'status' });
  const copy = async () => { // inside the application of Home Assistant, or without HTTPS, it may not be allowed
    let done = false;
    try { await navigator.clipboard.writeText(url); done = true; } catch { text.focus(); text.select(); try { done = document.execCommand('copy'); } catch { /* by hand */ } }
    copied.className = `small ${done ? 'good' : 'warn'}`; copied.textContent = done ? 'Enlace copiado' : 'No se ha podido copiar solo. El enlace está seleccionado: cópialo a mano';
  };
  body.replaceChildren(el('p', { className: 'soft small' }, 'Solo funciona en la app de Music Assistant, con la sesión iniciada en el servidor de casa. Al abrirlo, la música empieza a sonar en ese teléfono y sustituye lo que estuviera sonando.'),
    ...(missing > 0 ? [el('p', { className: 'warn small' }, `A Music Assistant ${missing === 1 ? 'le falta 1 canción' : `le faltan ${missing} canciones`} de este álbum. Si se acaba de añadir, espera unos minutos.`)] : []),
    text, el('div', { className: 'row' }, el('button', { className: 'main', onclick: copy }, 'Copiar')), copied);
}
const playButton = (s, all) => s.video ? watchButton(s.path, s.title) : listenButton(s.path, all.filter(x => !x.video));

// --- Genres --------------------------------------------------------------------------------------------------

const simple = text => text.normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase().trim();
const parted = text => (text || '').split(';').map(g => g.trim()).filter(Boolean);

// Chosen from a list, not written. The first one is the main one.
function genreBox(values) {
  const same = values.every(v => (v || '') === (values[0] || '')), first = same ? parted(values[0]) : [];
  let chosen = [...first], touched = false, all = null;
  const text = el('span', {}), panel = el('div', { className: 'panel', hidden: true }), rows = el('div', { className: 'options' }), note = el('p', { className: 'soft small', role: 'status' });
  const say = () => { text.textContent = chosen.join('; ') || (same || touched ? 'Ninguno' : SEVERAL); text.className = chosen.length ? '' : 'soft'; };
  const button = el('button', { type: 'button', className: 'select', 'aria-label': 'Género', 'aria-expanded': 'false', onclick: () => panel.hidden ? open() : shut() }, text, icon('down'));
  const search = el('input', { type: 'text', placeholder: 'Buscar un género', 'aria-label': 'Buscar un género', oninput: () => draw() });
  const was = el('span', { className: 'was', hidden: true }, icon('undo'), `Antes: ${wasText([first.join('; ')], same)}`);
  const told1 = () => { was.hidden = !touched; button.classList.toggle('changed', touched); touch(); };
  const set = next => { chosen = next; touched = !same || chosen.join(';') !== first.join(';'); told1(); say(); draw(); };
  const draw = () => {
    const wanted = simple(search.value), names = [...chosen, ...(all || []).map(g => g.name).filter(n => !chosen.includes(n))].filter(n => simple(n).includes(wanted));
    rows.replaceChildren(...names.map(n => el('label', { className: 'check' }, el('input', { type: 'checkbox', checked: chosen.includes(n), onchange: e => set(e.target.checked ? [...chosen, n] : chosen.filter(c => c !== n)) }), n)));
    if (!names.length) rows.append(el('p', { className: 'soft small' }, all ? 'No hay ninguno con ese nombre.' : 'Cargando…'));
    fresh.hidden = !all || !wanted || all.some(g => simple(g.name) === wanted); fresh.textContent = `Crear «${search.value.trim()}»`;
  };
  const load = async () => { try { all = await api('genres'); note.textContent = !same && !touched ? 'Tienen géneros distintos. Lo que elijas se pondrá en todas.' : ''; } catch (e) { note.textContent = e.message; } draw(); };
  const fresh = el('button', { type: 'button', hidden: true, onclick: async () => {
    const name = await newGenre(search.value);
    if (name) { search.value = ''; await load(); set([...chosen.filter(c => c !== name), name]); }
  } });
  const open = () => { panel.hidden = false; button.setAttribute('aria-expanded', 'true'); load(); search.focus({ preventScroll: true }); panel.scrollIntoView({ block: 'nearest' }); };
  const shut = () => { panel.hidden = true; button.setAttribute('aria-expanded', 'false'); search.value = ''; };
  panel.append(search, rows, fresh, note, el('div', { className: 'row' }, el('button', { type: 'button', className: 'main', onclick: () => { shut(); button.focus(); } }, 'Hecho'),
    el('button', { type: 'button', onclick: () => { touched = true; chosen = []; told1(); say(); draw(); } }, 'Quitar todos'), el('button', { type: 'button', onclick: () => { touched = false; chosen = [...first]; told1(); say(); draw(); } }, 'Dejar como estaba'), el('button', { type: 'button', onclick: async () => { await genresDialog(name => { if (!chosen.includes(name)) set([...chosen, name]); }); await load(); } }, 'Gestionar géneros')));
  const node = el('div', { className: 'field genres', onkeydown: e => { if (e.key === 'Escape' && !panel.hidden) { shut(); button.focus(); } } }, el('span', {}, LABELS.genres), button, panel, was);
  say();
  return { name: 'genres', values, node, change: () => touched ? chosen.join('; ') : undefined };
}
async function newGenre(text) {
  try { const { name } = await post('genres', { name: text }); toast(`Género «${name}» creado`); return name; } catch (e) {
    toast(e.message); return e.body?.same;
  }
}
// To create one without leaving what is being edited.
function genresDialog(use) {
  return new Promise(done => {
    const rows = el('ul', { className: 'list options' });
    const draw = async () => { try { rows.replaceChildren(...(await api('genres')).map(g => el('li', { className: 'pick' }, el('div', {}, g.name, el('div', { className: 'soft small' }, usedBy(g))), el('button', { onclick: () => { use(g.name); box.close(''); } }, 'Elegir')))); } catch (e) { toast(e.message); } };
    const box = el('dialog', { onclose: () => { box.remove(); done(); } }, el('h2', {}, 'Géneros'), genreForm(draw), rows,
      el('p', { className: 'soft small' }, 'Renombrar, unir y eliminar cambia muchas canciones: se hace en «Géneros», en la biblioteca.'), el('div', { className: 'row' }, el('button', { onclick: () => box.close('') }, 'Volver')));
    document.body.append(box); box.showModal(); draw();
  });
}
function genreForm(after) {
  const input = el('input', { type: 'text', placeholder: 'Nombre del género nuevo', 'aria-label': 'Nombre del género nuevo', onkeydown: e => { if (e.key === 'Enter') go(); } });
  const go = async () => { if (input.value.trim() && await newGenre(input.value)) { input.value = ''; after(); } };
  return el('div', { className: 'row' }, input, el('button', { className: 'main', onclick: go }, 'Crear'));
}
const usedBy = g => [g.songs + g.fixed > 0 ? `${files(g.songs + g.fixed)} de ${count(g.albums, 'álbum', 'álbumes')}` : 'Sin usar', g.fixed > 0 && `${g.fixed} no se ${g.fixed === 1 ? 'puede' : 'pueden'} cambiar por su formato`].filter(Boolean).join('. ');

// What Music Assistant does with the genres can only be changed there.
function genresElsewhere() {
  const g = state.ma_genres, off = g?.off?.length, twins = g?.twins || [];
  if (!off && !twins.length) return null;
  return el('div', { className: 'card' }, el('strong', {}, 'En Music Assistant los géneros no quedan igual que aquí'),
    off > 0 && [el('p', {}, 'Solo los pone en las canciones: los álbumes y los artistas no aparecen en su género. Para arreglarlo, en Music Assistant:'),
      el('ol', {}, el('li', {}, `Abre los ajustes de tu carpeta de música${g.off.some(Boolean) ? ` (${g.off.filter(Boolean).join(', ')})` : ''}.`), el('li', {}, 'En «Opciones de sincronización e importación», activa «Propagar los géneros de las canciones a álbumes y artistas».'), el('li', {}, 'Guarda y vuelve a sincronizar la carpeta.'))],
    twins.length > 0 && [el('p', {}, twins.length === 1 ? 'Tiene por separado dos géneros que son el mismo. Suele ser uno que ya traía y el de tus canciones:' : 'Tiene por separado géneros que son el mismo. Suelen ser los que ya traía y los de tus canciones:'),
      el('ul', {}, twins.map(t => el('li', {}, new Set(t).size === 1 ? `«${t[0]}», que allí sale ${t.length === 2 ? 'dos' : t.length} veces` : t.map(n => `«${n}»`).join(' y ')))),
      el('p', {}, 'Allí, en Géneros, elige el de tus canciones y usa «Fusionar géneros». Como destino, elige el que ya traía.')],
    el('p', { className: 'soft small' }, 'No hace falta cambiar tus archivos. Este aviso se quita solo uno o dos minutos después de arreglarlo.'));
}

async function genresScreen() {
  const all = await api('genres'), twins = new Map();
  for (const g of all) twins.set(simple(g.name), (twins.get(simple(g.name)) || 0) + 1);
  // The server says how many files there are, and nothing is done until a person has seen it.
  const change = async (names, to, question) => {
    const send = confirmed => post('genres/change', { names, to, confirmed });
    try {
      let made;
      try { made = await send(-1); } catch (e) {
        if (e.body?.confirm === undefined) throw e;
        if (!confirm(`${question}\n\n${e.body.confirm ? `Cambiará ${files(e.body.confirm)}. Se podrá deshacer.` : 'No lo tiene ninguna canción que se pueda editar, así que no cambia ningún archivo.'}`)) return;
        made = await send(e.body.confirm);
      }
      if (made.id) location.hash = `#generos/${made.id}`; else render();
    } catch (e) { toast(e.message); }
  };
  const boxes = all.map(g => el('input', { type: 'checkbox', className: 'box', 'aria-label': `Elegir ${g.name}`, onchange: () => mark() }));
  const picked = () => all.filter((_, n) => boxes[n].checked).map(g => g.name);
  const to = el('select', { 'aria-label': 'Con qué nombre se quedan' });
  const join = el('button', { className: 'main', onclick: () => { const names = picked(); change(names, to.value, `Se unirán ${names.map(n => `«${n}»`).join(', ')} en «${to.value}».`); } }, 'Unir');
  const bar = el('div', { className: 'row actions', hidden: true }, el('span', {}, 'Unir los elegidos en'), to, join);
  const mark = () => { const names = picked(); bar.hidden = names.length < 2; to.replaceChildren(...names.map(n => el('option', { value: n }, n))); };
  const rows = all.map((g, n) => el('li', { className: 'pick' }, state.manages && boxes[n],
    el('div', {}, el('a', { href: '#biblioteca?' + new URLSearchParams({ genero: g.name, q: '' }) }, g.name), el('div', { className: 'soft small' }, usedBy(g)),
      twins.get(simple(g.name)) > 1 && el('div', { className: 'warn small' }, 'Hay otro casi igual. Quizá sean el mismo.')),
    state.manages && el('button', { onclick: async () => { const name = await askName('Cambiar el nombre', g.name, 'Continuar'); if (name && name !== g.name) change([g.name], name, `«${g.name}» pasará a llamarse «${name}».`); } }, 'Renombrar'),
    state.manages && el('button', { className: 'danger', onclick: () => change([g.name], null, `Se eliminará «${g.name}»${g.songs ? ' de las canciones que lo tienen' : ''}.`) }, 'Eliminar')));
  const look = el('input', { type: 'search', placeholder: 'Buscar un género', 'aria-label': 'Buscar un género', oninput: () => all.forEach((g, n) => { rows[n].hidden = !simple(g.name).includes(simple(look.value)); }) });
  return [el('h1', {}, 'Géneros'),
    el('p', { className: 'soft' }, 'Son los que tienen las canciones, más los que alguien haya creado. Los que traiga un álbum al importarlo se añaden solos.'), genresElsewhere(),
    state.can_write && genreForm(() => render(true)), all.length > 8 && el('div', { className: 'row' }, look),
    state.manages && all.length > 1 && el('p', { className: 'soft small' }, 'Para unir varios, márcalos.'),
    all.length ? el('ul', { className: 'list' }, rows) : el('p', { className: 'soft' }, 'Todavía no hay ninguno.'), bar];
}

async function genreChange(id) {
  const c = await api(`genres/changes/${id}`), done = c.albums.filter(a => ['done', 'expired'].includes(a.state)), undone = c.albums.some(a => a.state === 'undone') && !done.length;
  if (c.working && !c.stopped) { const mine = shown; setTimeout(() => { if (mine === shown) render(true); }, 2000); } else await poll();
  const act = (what, question) => async () => { if (!confirm(question)) return; try { await post(`genres/changes/${id}/${what}`); } catch (e) { toast(e.message); } render(); };
  return [back('#generos', 'Géneros'), el('h1', {}, c.title || 'Cambio de género'),
    el('p', { className: c.working ? 'soft' : done.length ? 'good' : undone ? 'soft' : 'bad' }, c.stopped ? 'Detenido por seguridad' : c.working ? `Guardando: ${c.ended} de ${count(c.albums.length, 'álbum', 'álbumes')}…` : undone ? 'Cambio deshecho' : `${done.length} de ${count(c.albums.length, 'álbum guardado', 'álbumes guardados')}`),
    c.working && !c.stopped && el('progress', { max: c.albums.length, value: c.ended, 'aria-label': 'Progreso' }),
    c.working && el('p', { className: 'soft small' }, 'Puedes salir de esta página: sigue solo, y lo encontrarás en el historial.'),
    el('p', { className: 'soft small' }, `${c.user_name}, ${date(c.created)}`),
    state.manages && el('div', { className: 'row' }, c.waiting > 0 && el('button', { className: 'danger', onclick: act('cancel', `${count(c.waiting, 'álbum', 'álbumes')} sin empezar se ${c.waiting === 1 ? 'quedará' : 'quedarán'} como están. ¿Cancelar?`) }, 'Cancelar lo que queda'),
      !c.working && c.undoable && el('button', { className: 'danger', onclick: act('undo', 'Las canciones volverán a tener los géneros de antes. ¿Deshacer?') }, 'Deshacer este cambio')),
    el('ul', { className: 'list' }, c.albums.map(a => el('li', { className: 'entry' }, el('div', {}, a.title, a.songs > 0 && el('div', { className: 'soft small' }, files(a.songs)), a.reason ? el('div', { className: 'bad small' }, `${EDIT_REASONS[a.reason] || a.reason} ${a.message || ''}`) : a.state === 'done' && a.message && el('div', { className: 'warn small' }, a.message)), el('div', { className: 'small' }, a.state === 'queued' ? 'En cola' : EDIT_STATES[a.state]))))];
}

// --- Songs in other formats ------------------------------------------------------------------------------------

const TARGETS = { flac: 'FLAC', m4a: 'M4A', mp3: 'MP3' };

async function formatsScreen() {
  if (!state.can_write) return [el('h1', {}, 'Otros formatos'), el('p', {}, 'Solo puedes consultar la biblioteca.')];
  const got = await api('formats'), folders = new Map();
  if (!got.files.length) return [el('h1', {}, 'Otros formatos'), el('p', { className: 'soft' }, 'Todos los archivos de música de la biblioteca se pueden editar.')];
  const items = got.files.map(f => ({ ...f, box: el('input', { type: 'checkbox', className: 'box', disabled: f.protected, 'aria-label': `Elegir ${f.path.split('/').pop()}`, onchange: () => mark() }) }));
  for (const f of items) { const at = f.path.split('/').slice(0, -1).join('/'); folders.set(at, [...(folders.get(at) || []), f]); }
  const to = el('select', { 'aria-label': 'Formato nuevo' }, el('option', { value: 'suggested' }, 'El propuesto para cada uno'), got.targets.map(t => el('option', { value: t }, TARGETS[t])));
  const go = el('button', { className: 'main', disabled: true, onclick: async () => {
    const chosen = items.filter(f => f.box.checked), dsd = chosen.some(f => f.kind === 'dsd');
    if (!confirm(`Se crearán ${count(chosen.length, 'archivo nuevo', 'archivos nuevos')}. Los originales no cambian: después podrás decidir si los mantienes.${dsd ? ' De los DSD se guarda una versión a 88,2 kHz y 24 bits, que no es idéntica.' : ''} ¿Convertir?`)) return;
    const body = { to: to.value, files: chosen.map(f => ({ path: f.path, version: f.version })) };
    go.disabled = true;
    try {
      const made = await convertThem(body);
      if (made) location.hash = `#conversion/${made.id}`;
    } catch (e) { toast(e.message); } finally { mark(); }
  } }, 'Convertir');
  const all = el('input', { type: 'checkbox', onchange: () => { items.forEach(f => { if (!f.protected) f.box.checked = all.checked; }); mark(); } });
  const heads = [];
  const mark = () => { const n = items.filter(f => f.box.checked).length; go.disabled = !n; go.textContent = n ? `Convertir ${files(n)}` : 'Convertir'; all.checked = n > 0 && items.every(f => f.protected || f.box.checked); heads.forEach(h => h()); };
  return [back('#biblioteca', 'Biblioteca'), el('h1', {}, 'Otros formatos'),
    el('p', { className: 'soft' }, 'Estos archivos no se pueden editar aquí. Puedes convertirlos: se crea un archivo nuevo y el original no se toca.'),
    el('div', { className: 'row' }, el('label', { className: 'check' }, all, `Elegir todos (${items.length})`)),
    [...folders].map(([at, some]) => {
      const free = some.filter(f => !f.protected), box = el('input', { type: 'checkbox', className: 'box', disabled: !free.length, 'aria-label': `Elegir la carpeta ${at}`, onchange: () => { free.forEach(f => { f.box.checked = box.checked; }); mark(); } });
      heads.push(() => { box.checked = free.length > 0 && free.every(f => f.box.checked); });
      return el('div', { className: 'card' }, el('label', { className: 'check' }, box, el('strong', { className: 'pre' }, at || 'Biblioteca')), el('ul', { className: 'list' }, some.map(f => el('li', { className: 'pick' }, f.box,
        el('div', {}, f.path.split('/').pop(), el('div', { className: 'soft small' }, [f.format, time(f.length), room(f.size), f.protected ? '' : `propuesto: ${TARGETS[f.suggested]}`].filter(Boolean).join(', ')),
          f.protected && el('div', { className: 'warn small' }, 'Protegido contra copia: no se puede convertir.'),
          f.taken.length > 0 && el('div', { className: 'soft small' }, `Ya hay otro con el mismo nombre en ${f.taken.map(t => TARGETS[t]).join(' y ')}.`)),
        !f.protected && listenButton(f.path)))));
    }),
    el('p', { className: 'soft small' }, 'Se propone FLAC para lo que no tiene pérdida, y M4A de alta calidad para lo demás. Convertir algo que ya tiene pérdida a FLAC ocupa más y no suena mejor.'),
    el('div', { className: 'row actions' }, el('label', { className: 'row inline' }, 'Convertir a', to), go)].flat();
}

// --- Songs that cannot be read

async function problemsScreen(args) {
  if (!state.can_write) return [el('h1', {}, 'Archivos con problemas'), el('p', {}, 'Solo puedes consultar la biblioteca.')];
  const only = args.get('ruta'), from = args.get('volver'), got = await api('problems'), found = got.files.filter(f => !only || f.path === only), mends = state.manages;
  const top = [back(from ? `#${from}` : '#biblioteca', from ? 'Volver' : 'Biblioteca'), el('h1', {}, 'Archivos con problemas')];
  if (got.checking && !only) { const mine = shown; setTimeout(() => { if (mine === shown && !items.some(f => f.box?.checked) && !main.querySelector('label.button input:disabled')) render(true); }, 4000); }
  const looking = got.checking && el('p', { className: 'soft small' }, got.checking.total ? `Revisando la biblioteca: ${got.checking.done} de ${got.checking.total}. Pueden aparecer más.` : 'Falta por revisar la biblioteca. Pueden aparecer más.');
  const items = found.map(f => ({ ...f, name: f.path.split('/').pop(), box: mends && !only && el('input', { type: 'checkbox', className: 'box', disabled: f.saving, 'aria-label': `Elegir ${f.path.split('/').pop()}`, onchange: () => mark() }) }));
  if (!items.length) return [...top, looking, el('p', { className: 'soft' }, only ? 'Ese archivo ya se puede leer, o ya no está.' : 'No se ha encontrado ningún archivo que no se pueda leer.')];
  const send = some => some.map(f => ({ path: f.path, version: f.version }));
  const mend = async some => { try { location.hash = `#reparacion/${(await post('repairs', { files: send(some) })).id}`; } catch (e) { toast(e.message); } };
  const bin = async some => {
    if (!confirm(`${some.length === 1 ? `«${some[0].name}» irá` : `${files(some.length)} irán`} a la papelera. Se ${some.length === 1 ? 'puede' : 'pueden'} recuperar mientras nadie la vacíe. ¿Seguir?`)) return;
    try { const { edits } = await post('problems/trash', { files: send(some), confirmed: some.length }); location.hash = edits.length === 1 ? `#cambio/${edits[0]}` : '#historial'; } catch (e) { toast(e.message); }
  };
  const some = [el('button', { className: 'main', disabled: true, onclick: () => mend(items.filter(f => f.box.checked)) }, 'Analizar y reparar'), el('button', { className: 'danger', disabled: true, onclick: () => bin(items.filter(f => f.box.checked)) }, 'A la papelera')];
  const all = el('input', { type: 'checkbox', onchange: () => { items.forEach(f => { if (!f.saving) f.box.checked = all.checked; }); mark(); } });
  const mark = () => { const n = items.filter(f => f.box.checked).length; for (const b of some) b.disabled = !n; some[0].textContent = n ? `Analizar y reparar ${files(n)}` : 'Analizar y reparar'; all.checked = n > 0 && items.every(f => f.saving || f.box.checked); };
  return [...top, el('p', { className: 'soft' }, 'Estos archivos no se pueden leer bien, así que no se pueden editar. El resto de su álbum no se ve afectado.'), looking,
    !mends && el('p', { className: 'card' }, 'Repararlos, sustituirlos o llevarlos a la papelera lo puede hacer un administrador de la música.'),
    mends && !only && items.length > 1 && el('label', { className: 'check' }, all, `Elegir todos (${items.length})`),
    el('ul', { className: 'list' }, items.map(f => el('li', { className: 'pick' }, f.box, el('div', { className: 'grow' }, el('strong', { className: 'pre' }, f.name), el('div', { className: 'soft small pre' }, f.path.split('/').slice(0, -1).join('/')),
      el('div', { className: 'warn' }, whyBroken(f)), el('div', { className: 'soft small' }, [room(f.size), f.saving && 'cambiando ahora'].filter(Boolean).join(', ')),
      mends && !f.saving && el('div', { className: 'row' }, !['empty', 'blank', 'headless', 'not_allowed', 'unreadable'].includes(f.cause) && el('button', { 'aria-label': `Analizar y reparar ${f.name}`, onclick: () => mend([f]) }, 'Analizar y reparar'), swapButton(f),
        el('button', { className: 'danger', 'aria-label': `Llevar ${f.name} a la papelera`, onclick: () => bin([f]) }, 'A la papelera')),
      ['empty', 'blank', 'headless'].includes(f.cause) && el('div', { className: 'soft small' }, 'No tiene arreglo: hace falta otra copia.')),
      !['empty', 'blank', 'headless'].includes(f.cause) && listenButton(f.path)))),
    mends && !only && el('div', { className: 'row actions' }, some)].flat();
}

// Bring a good copy. It is only prepared: a person decides later.
function swapButton(f) {
  const text = el('span', {}, 'Sustituir por otra copia'), input = el('input', { type: 'file', accept: '.flac,.m4a,.mp3', 'aria-label': `Sustituir ${f.path.split('/').pop()} por otra copia`, onchange: async () => {
    const file = input.files[0];
    if (!file) return;
    input.disabled = true;
    try {
      const made = await post('replacements', { file: { path: f.path, version: f.version }, name: file.name, size: file.size });
      for (let at = 0; at < file.size;) {
        text.textContent = `Subiendo: ${Math.floor(at / file.size * 100)} %`;
        try { at = (await part(`replacements/${made.part}?offset=${at}`, file.slice(at, at + PART))).received; } catch (e) { if (e.status !== 409 || !(e.body?.received > at)) throw e; at = e.body.received; }
      }
      location.hash = `#reparacion/${made.id}`;
    } catch (e) { toast(e.message); text.textContent = 'Sustituir por otra copia'; } finally { input.disabled = false; input.value = ''; }
  } });
  return el('label', { className: 'button' }, text, input);
}

async function repairScreen(id) {
  if (!state.manages) return [el('h1', {}, 'Reparar'), el('p', {}, 'Eso solo lo puede hacer un administrador de la música.')];
  const got = await api(`repairs/${id}`), swap = got.swap, ready = got.files.filter(f => f.state === 'ready'), ended = got.files.filter(f => !['queued', 'receiving'].includes(f.state)).length;
  if (got.working) { const mine = shown; setTimeout(() => { if (mine === shown) render(true); }, 1500); }
  const doubt = f => f.same === false || f.missing || f.rough || f.differs || f.taken || f.partial || f.lost_marks, name = f => f.path.split('/').pop(), sure = new Map(), pick = new Map();
  const use = el('button', { className: 'main', onclick: async () => {
    const chosen = ready.filter(f => pick.get(f.id).checked);
    use.disabled = true;
    try {
      const { edits } = await post(`repairs/${id}/accept`, { files: chosen.map(f => f.id), sure: chosen.filter(doubt).map(f => f.id) });
      if (got.files.length === 1) location.hash = `#cambio/${edits[0]}`; else render();
    } catch (e) { toast(e.message); } finally { mark(); }
  } }, 'Usar');
  const mark = () => { const n = ready.filter(f => pick.get(f.id)?.checked).length; use.disabled = !n || got.working; use.textContent = ready.length > 1 ? `Usar ${n === 1 ? 'la elegida' : `las ${n} elegidas`}` : swap ? 'Sustituir la original' : 'Usar la reparada'; };
  const says = f => [
    swap ? el('div', { className: 'good' }, 'La copia que has subido se lee bien.') : f.identical ? el('div', { className: 'good' }, `Solo estaba mal la extensión. Se llamará «${f.name}», y el archivo no cambia por dentro.`)
      : !doubt(f) ? el('div', { className: 'good' }, 'Tiene arreglo, y suena exactamente igual.') : el('div', { className: 'warn strong' }, f.same && !f.missing && !f.rough ? 'Tiene arreglo y suena exactamente igual, pero:' : 'Tiene arreglo, pero no queda igual:'),
    f.missing && el('div', { className: 'warn' }, `Faltan unos ${Math.round(f.missing)} segundos: se perdieron en el original, y no se pueden recuperar.`),
    f.same === false && el('div', { className: 'warn' }, 'El sonido no es exactamente el mismo. Escucha las dos antes de decidir.'), f.rough && el('div', { className: 'warn' }, 'Tiene trozos dañados que pueden oírse mal o saltarse.'),
    f.differs && el('div', { className: 'warn' }, `No dura lo mismo: la original, ${time(f.old_length)}, y la nueva, ${time(f.length)}. Comprueba que es la misma canción.`),
    f.taken && el('div', { className: 'warn' }, `Ya hay otro archivo llamado «${f.name}». Puede que ya tengas una copia buena. Si sigues, este llevará un número en el nombre, y su archivo de letra (.lrc), si lo tiene, no.`),
    f.partial && el('div', { className: 'warn' }, 'Parte de sus datos no se podían leer: puede faltar la letra, la carátula o alguna etiqueta. Revísalos después.'),
    f.lost_marks && el('div', { className: 'warn' }, 'Se pierde su índice de capítulos o canciones.'),
    f.filled?.length > 0 && el('div', { className: 'soft small' }, `${swap ? 'Tendrá los datos de la canción a la que sustituye' : 'Estos datos no se podían leer, y se ponen los de la última lectura de la biblioteca'}: ${f.filled.map(n => (LABELS[n] || n).toLowerCase()).join(', ')}.`),
    !swap && f.partial && f.no_cover && el('div', { className: 'soft small' }, 'No se ha podido recuperar la carátula de dentro del archivo.'),
    f.to_convert && el('div', { className: 'soft small' }, 'Seguirá sin poderse editar por su formato, pero podrás convertirla desde «Otros formatos».'),
    el('div', { className: 'soft small' }, `${swap || !f.identical ? `Se llamará «${f.name}». ` : ''}Dura ${time(f.length)} y ocupa ${room(f.size)}.`)];
  const row = f => {
    if (f.state === 'queued' || f.state === 'receiving') return el('div', { className: 'soft' }, 'Analizando…');
    if (f.state === 'accepted') return el('div', {}, el('a', { href: `#cambio/${f.edit}?volver=reparacion/${id}` }, 'Elegida. Ver el cambio'));
    if (f.state !== 'ready') return [el('div', { className: 'bad' }, f.state === 'failed' ? EDIT_REASONS[f.reason] || f.reason : f.reason === 'no_sound' && f.cause ? `${whyBroken(f)} ${HOPELESS.no_sound}` : HOPELESS[f.reason] || f.reason),
      f.state === 'hopeless' && f.reason !== 'fine' && el('div', { className: 'soft small' }, swap ? 'Prueba con otro archivo. No se ha cambiado nada.' : 'No tiene arreglo: hace falta otra copia. No se ha cambiado nada.')];
    const box = el('input', { type: 'checkbox', className: 'box', checked: !doubt(f), onchange: mark });
    pick.set(f.id, box);
    const both = [{ path: f.path, title: `${name(f)} (original)` }, { path: `/repairs/${f.id}/listen`, title: `${name(f)} (${swap ? 'nueva' : 'reparada'})` }];
    return [says(f), el('div', { className: 'row' }, f.old_length ? el('span', { className: 'row inline' }, listenButton(both[0].path, both), 'Original') : el('span', { className: 'soft small' }, 'La original no se puede escuchar.'), el('span', { className: 'row inline' }, listenButton(both[1].path, both), swap ? 'La nueva' : 'Reparada')),
      doubt(f) || ready.length > 1 ? el('label', { className: 'check' }, box, doubt(f) ? 'La he revisado y quiero usarla' : 'Usarla') : (box.checked = true, null)];
  };
  const list = el('ul', { className: 'list mending' }, got.files.map(f => el('li', {}, el('strong', { className: 'pre' }, name(f)), el('div', { className: 'soft small pre' }, f.path.split('/').slice(0, -1).join('/')), !swap && f.cause && f.state === 'ready' && el('div', { className: 'soft' }, whyBroken(f)), row(f))));
  mark();
  return [back('#problemas', 'Archivos con problemas'), el('h1', {}, swap ? 'Sustituir una canción' : 'Reparar'),
    got.working && [el('p', { className: 'soft' }, got.files.length > 1 ? `Analizando: ${ended} de ${got.files.length}…` : 'Analizando…'), got.files.length > 1 && el('progress', { max: got.files.length, value: ended, 'aria-label': 'Progreso del análisis' })],
    el('p', { className: 'soft small' }, 'En la biblioteca no cambia nada hasta que lo decidas. La original irá a la papelera, y se puede deshacer. Lo que no decidas se borra en un día.'), list,
    el('div', { className: 'row actions' }, ready.length > 0 && use, got.files.some(f => f.state !== 'accepted') && !got.working && el('button', { onclick: async () => { try { await post(`repairs/${id}/discard`); } catch (e) { return toast(e.message); } location.hash = '#problemas'; } }, 'Dejarlo como está'))].flat();
}

async function conversionScreen(id) {
  const c = await api(`conversions/${id}`), made = c.songs.filter(s => ['done', 'expired'].includes(s.state)), undone = c.songs.every(s => ['undone', 'failed'].includes(s.state)) && c.songs.some(s => s.state === 'undone');
  if (c.working && !c.stopped) { const mine = shown; setTimeout(() => { if (mine === shown) render(true); }, 2000); } else await poll();
  const gone = c.originals && ['done', 'purged'].includes(c.originals.state), size = name => room(made.reduce((n, s) => n + s[name], 0));
  const act = (path, body, question) => async () => { if (!confirm(question)) return; try { await post(`conversions/${id}/${path}`, body); } catch (e) { toast(e.message); } render(); };
  const film = c.video;
  return [back('#historial', 'Historial'), el('h1', {}, c.title || 'Conversión'),
    el('p', { className: c.working ? 'soft' : made.length ? 'good' : undone ? 'soft' : 'bad' }, c.stopped ? 'Detenido por seguridad' : c.working ? c.ended < c.songs.length ? `${film ? 'Extrayendo el audio' : 'Convirtiendo'}: ${c.ended} de ${c.songs.length}…` : 'Moviendo los originales…'
      : undone ? film ? 'Deshecho: se han quitado las canciones creadas' : 'Conversión deshecha' : film ? `Audio extraído de ${made.length} de ${count(c.songs.length, 'vídeo', 'vídeos')}` : `${made.length} de ${c.songs.length} convertidos`),
    c.working && !c.stopped && el('progress', { max: c.songs.length, value: c.ended, 'aria-label': 'Progreso de la conversión' }),
    c.waiting > 0 && state.can_write && el('p', {}, el('button', { className: 'danger', onclick: act('cancel', {}, `No se convertirán ${files(c.waiting)} que aún no han empezado. ¿Cancelar?`) }, 'Cancelar lo que queda')),
    c.working && el('p', { className: 'soft small' }, 'Puedes salir de esta página: sigue solo, y lo encontrarás en el historial.'),
    el('p', { className: 'soft small' }, `${c.user_name}, ${date(c.created)}`),
    c.originals?.state === 'failed' && el('p', { className: 'bad' }, `Los originales siguen en su sitio. ${EDIT_REASONS[c.originals.reason] || ''} ${c.originals.message || ''}`),
    !c.working && made.length > 0 && film && el('div', { className: 'card' }, el('p', {}, `${made.length === 1 ? 'La canción está' : 'Las canciones están'} junto a ${made.length === 1 ? 'su vídeo' : 'sus vídeos'}, que no ${made.length === 1 ? 'ha' : 'han'} cambiado.`),
      c.undoable && state.can_write && el('div', { className: 'row' }, el('button', { className: 'danger', onclick: act('undo', {}, 'Se quitarán las canciones creadas. Los vídeos se quedan. ¿Deshacer?') }, 'Deshacer'))),
    !c.working && made.length > 0 && !film && el('div', { className: 'card' }, el('strong', {}, gone ? c.originals.state === 'purged' ? 'Los originales se han borrado definitivamente' : 'Los originales están en la papelera' : '¿Qué hacemos con los originales?'),
      c.retirable < made.length && el('p', { className: 'warn' }, `${files(made.length - c.retirable)} originales tienen capítulos o un índice de canciones que los nuevos no conservan. Esos se quedan en su sitio.`),
      !gone && el('p', {}, `Los nuevos se han comprobado: se leen enteros y duran lo mismo. Los originales ocupan ${size('old_size')} y los nuevos ${size('new_size')}.`),
      !gone && el('p', { className: 'soft small' }, 'Si mantienes los dos, Music Assistant puede mostrar cada canción dos veces. No hace falta decidirlo ahora.'),
      !gone && c.retirable > 0 && !state.manages && el('p', { className: 'soft small' }, 'Solo un administrador de la música puede llevar los originales a la papelera.'),
      el('div', { className: 'row' }, !gone && c.retirable > 0 && state.manages && el('button', { className: 'danger', onclick: act('retire', { files: c.retirable }, `${files(c.retirable)} originales irán a la papelera. Se pueden recuperar mientras nadie la vacíe. ¿Seguir?`) }, 'Llevar los originales a la papelera'),
        !gone && el('a', { className: 'button', href: '#biblioteca' }, 'Mantener los dos'),
        !c.undoable && c.recoverable && state.can_write && el('button', { onclick: act('undo', {}, 'Los originales volverán a su sitio. ¿Recuperar?') }, 'Recuperar los originales'),
        c.undoable && c.originals?.state !== 'purged' && state.can_write && el('button', { className: 'danger', onclick: act('undo', {}, `Se quitarán los archivos nuevos${gone ? ' y volverán los originales' : ''}. ¿Deshacer?`) }, 'Deshacer la conversión'))),
    el('ul', { className: 'list' }, c.songs.map(s => el('li', { className: 'pick' }, el('div', {}, (s.new || s.path).split('/').pop(), el('div', { className: 'soft small pre' }, s.path),
      el('div', { className: `small ${{ failed: 'bad', done: 'good' }[s.state] || 'soft'}` }, s.reason ? EDIT_REASONS[s.reason] || s.reason : s.state === 'queued' ? 'En cola' : ['done', 'expired'].includes(s.state) ? film ? s.identical ? 'Extraído. Es el mismo sonido, sin convertir' : 'Extraído y convertido a M4A' : s.identical ? 'Convertido. Suena exactamente igual' : 'Convertido' : EDIT_STATES[s.state])),
      ['done', 'expired'].includes(s.state) && state.can_write && listenButton(s.new))))];
}

// --- Identifying again an album of the library --------------------------------------------------------------

const LOOKUP_STATES = { service_down: 'El servicio no responde. Prueba más tarde.', unreadable: 'No se puede leer alguna de sus canciones. Vuelve a leer la biblioteca.', failed: 'Ha fallado por un error inesperado. El detalle está en el registro de la aplicación.' };

const linkText = () => `Enlace de la edición en ${(state.services?.metadata || []).join(' o ') || 'MusicBrainz'}`;
const rights = c => ['Derechos: ', c.link ? outside(c.link, c.owner || 'ver el origen') : c.owner || 'no consta de quién son'];
const fromFanart = () => outside('https://fanart.tv/', 'Imagen de fanart.tv');
const source = c => el('a', { href: `https://musicbrainz.org/release/${c.release}`, target: '_blank', rel: 'noreferrer' }, 'Ver en MusicBrainz');

async function lookupScreen(id, args) {
  const home = `#album/${id}`, go = async release => {
    try { location.hash = `#identificar/${id}?busqueda=${(await post('lookups', { album: Number(id), ...(release && { release }) })).id}`; } catch (e) { toast(e.message); }
  };
  const link = el('input', { type: 'text', placeholder: linkText(), 'aria-label': linkText() });
  const head = [back(home, 'Volver al álbum'), el('h1', {}, 'Volver a identificar')];
  const search = el('div', { className: 'row' }, el('button', { onclick: () => go() }, 'Buscar el álbum'), link, el('button', { onclick: () => link.value.trim() && go(link.value) }, 'Usar este enlace'));
  if (!args.get('busqueda')) return [...head, el('p', { className: 'soft' }, 'Busca el álbum y te enseña las diferencias. No cambia nada hasta que lo aceptes.'), search];
  const got = await api(`lookups/${encodeURIComponent(args.get('busqueda'))}`);
  if (got.state === 'queued') { const mine = shown; setTimeout(() => { if (mine === shown) render(true); }, 1000); return [...head, el('p', {}, `Buscando en ${(state.services?.metadata || []).join(' y ')}…`)]; }
  if (got.state !== 'done') return [...head, el('p', { className: 'bad' }, LOOKUP_STATES[got.state] || got.state), search];
  if (!got.candidates.length) return [...head, el('p', {}, 'No se ha encontrado. Puedes pegar el enlace de la edición.'), search];
  const out = el('div');
  const cards = got.candidates.map((c, n) => el('label', { className: 'card choice' }, el('input', { type: 'radio', name: 'release', checked: n === 0, onchange: () => compare(c) }),
    el('div', {}, el('strong', {}, `${c.artist} - ${c.album}`), c.disambiguation && ` (${c.disambiguation})`,
      el('div', {}, [c.year, country(c.country), c.label, c.media, songs(c.track_count), c.catalognum].filter(Boolean).join(', ')),
      el('div', { className: 'soft small' }, `Parecido: ${Math.floor(c.similarity * 100)} %. `, source(c)),
      c.missing.length > 0 && el('div', { className: 'warn small' }, `Al álbum le faltan: ${c.missing.slice(0, 6).join(', ')}${c.missing.length > 6 ? '…' : ''}`),
      c.extra.length > 0 && el('div', { className: 'warn small' }, `${songs(c.extra.length)} sin pareja en esta edición. No cambiarán.`))));
  compare(got.candidates[0]);
  return [...head, el('h2', {}, count(cards.length, 'edición encontrada', 'ediciones encontradas')), cards, got.unread.length > 0 && el('p', { className: 'card' }, `${songs(got.unread.length)} de este álbum no se ${got.unread.length === 1 ? 'puede leer, y no cambiará' : 'pueden leer, y no cambiarán'}. `, el('a', { href: '#problemas' }, 'Ver qué pasa')), out, el('h2', {}, 'Buscar otra vez'), search].flat();

  function compare(c) {
    // The same change in several songs is accepted at once.
    const groups = new Map();
    got.songs.forEach((s, n) => { for (const name of c.tracks[n] ? ['album', 'albumartist', 'year', 'comp', 'disc', 'track', 'title', 'artist'] : []) {
      const after = c.tracks[n][name] ?? (name === 'comp' ? false : null), before = s.fields[name] ?? null;
      const artists = c.tracks[n][name + 's'], same = Array.isArray(artists) && artists.length > 1 && before === artists.join('; ');
      if (after === null || after === before || same) continue;
      const text = put(name, before, after), key = ['title', 'track'].includes(name) ? text + s.path : text;
      groups.set(key, { name, text, paths: [...(groups.get(key)?.paths || []), s.path] });
    } });
    const rows = [...groups.values()].map(g => ({ ...g, box: el('input', { type: 'checkbox', className: 'box', checked: true, 'aria-label': g.text }) }));
    const link = el('input', { type: 'checkbox', checked: true });
    const all = on => rows.forEach(r => { r.box.checked = on; });
    out.replaceChildren(el('h2', {}, 'Qué cambia'), rows.length ? el('div', { className: 'row' }, el('button', { onclick: () => all(true) }, 'Marcar todo'), el('button', { onclick: () => all(false) }, 'Desmarcar todo'))
      : el('p', {}, 'Los datos ya coinciden con los de esta edición.'),
    el('ul', { className: 'list' }, rows.map(r => el('li', { className: 'pick' }, r.box, el('div', {}, r.text, el('div', { className: 'soft small' }, r.paths.length === 1 ? r.paths[0].split('/').pop() : songs(r.paths.length)))))),
    el('label', { className: 'check' }, link, 'Guardar también a qué edición de MusicBrainz corresponde'),
    el('div', { className: 'row actions' }, el('button', { className: 'main', onclick: async () => {
      const accept = {};
      for (const r of rows.filter(r => r.box.checked)) for (const p of r.paths) (accept[p] ||= []).push(r.name);
      if (!Object.keys(accept).length && !link.checked) return toast('No has elegido ningún cambio');
      try {
        const made = await twice(confirmed => post(`lookups/${encodeURIComponent(args.get('busqueda'))}/accept`, { release: c.release, link: link.checked, accept, ...confirmed }), n => `Vas a cambiar ${files(n)} de una vez. ¿Seguro que quieres guardar?`);
        if (made) location.hash = `#cambio/${made.id}?volver=album/${id}`;
      } catch (e) { toast(e.message); }
    } }, 'Guardar los cambios marcados'), el('a', { className: 'button', href: home }, 'Cancelar')));
  }
}

// --- Uploading ----------------------------------------------------------------------------------------

const PART = 8 * 1024 * 1024;
let uploading = null; // survives changing screen

async function part(path, blob) {
  for (let tries = 0; ; tries++) {
    try { return await api(path, { method: 'POST', body: blob }); } catch (e) {
      if (!e.retry || tries >= 4) throw e;
      await new Promise(r => setTimeout(r, 1500 * (tries + 1)));
    }
  }
}

async function upload(files, copy = false, extract = false) {
  if (!files.length || uploading) return;
  const total = files.reduce((n, f) => n + f.size, 0);
  const job = uploading = { sent: 0, total, name: '', stop: false, error: null, id: null };
  try {
    if (total > state.limits.upload) throw new Error(`Son demasiados datos: el máximo es ${room(state.limits.upload)} por subida. Un administrador de Home Assistant puede ampliarlo en la configuración de la aplicación`);
    job.id = (await post('uploads')).id;
    for (const f of files) {
      job.name = f.name;
      const entry = await post(`uploads/${job.id}/files`, { name: f.webkitRelativePath || f.name, size: f.size });
      let at = 0;
      while (!entry.skip && at < f.size) {
        if (job.stop) throw new Error('Subida cancelada');
        try {
          at = (await part(`uploads/${job.id}/files/${entry.file}?offset=${at}`, f.slice(at, at + PART))).received;
        } catch (e) {
          // The answer to a part was lost: go on from where the server is.
          if (e.status !== 409 || !(e.body?.received > at)) throw e;
          at = e.body.received;
        }
        drawUpload(job.sent + at);
      }
      job.sent += f.size; drawUpload(job.sent);
    }
    if (copy) {
      const made = await post('restores', { upload: job.id });
      uploading = null; drawBox(); location.hash = `#restauracion/${made.id}`;
      return;
    }
    await post(`uploads/${job.id}/finish`, { extract });
    uploading = null; drawBox();
    toast('Subida terminada. Se está analizando.');
    location.hash = `#importacion/${job.id}`;
  } catch (e) {
    if (job.id) post(`uploads/${job.id}/cancel`).catch(() => {});
    uploading = null;
    drawBox(); if (/^#copias/.test(location.hash)) await render();
    toast(e.message);
  }
}

function drawUpload(sent) {
  if (!uploading) return;
  for (const bar of document.querySelectorAll('.bar')) {
    bar.value = uploading.total ? sent / uploading.total : 1;
    bar.nextElementSibling.textContent = `${Math.round(sent / 1048576)} de ${Math.round(uploading.total / 1048576)} MB. ${uploading.name}`;
  }
}

function sending() {
  return [el('h2', {}, 'Subiendo'), el('p', {}, 'Mantén esta página abierta hasta que termine.'),
    el('progress', { className: 'bar', max: 1, value: 0, 'aria-label': 'Progreso de la subida' }), el('p', { className: 'soft small pre' }, 'Preparando…'),
    el('button', { onclick: () => { uploading.stop = true; } }, 'Cancelar')];
}
// Where files are left. It stays while the list below changes.
function drawBox() { $('box').replaceChildren(...(!state.can_write ? [] : uploading ? sending() : uploadBox()).filter(Boolean)); }

function uploadBox() {
  const pick = (label, props) => el('label', { className: 'button' }, label, el('input', { type: 'file', multiple: true, ...props,
    onchange: e => { const files = [...e.target.files]; start(files); } }));
  const sound = el('input', { type: 'checkbox' });
  const start = files => { const going = upload(files, false, sound.checked); drawBox(); return going; };
  const drop = el('div', { className: 'drop' },
    el('p', { className: 'strong' }, icon('upload'), matchMedia('(pointer: fine)').matches ? 'Suelta aquí un álbum o un ZIP' : 'Sube un álbum o un ZIP'),
    el('div', { className: 'row', style: 'justify-content:center' },
      pick('Archivos', { accept: '.flac,.m4a,.mp3,.zip,.jpg,.jpeg,.lrc,.mp4,.m4v,.mov,.mkv,.webm,.avi,.wmv,.mpg,.mpeg,audio/*,video/*' }),
      'webkitdirectory' in HTMLInputElement.prototype && matchMedia('(pointer: fine)').matches && pick('Una carpeta', { webkitdirectory: true })),
    el('p', { className: 'soft small' }, `Música en FLAC, M4A y MP3, y vídeos. Hasta ${room(state.limits.upload)} por subida.${state.fits < state.limits.upload ? ` Ahora solo caben unos ${room(state.fits)}: queda poco espacio en Home Assistant.` : ''}${state.limits.upload < 20 * 1073741824 ? ' Un administrador de Home Assistant puede ampliarlo hasta 20 GB en la configuración de la aplicación.' : ''}`));
  drop.addEventListener('dragover', e => { e.preventDefault(); drop.classList.add('over'); });
  drop.addEventListener('dragleave', () => drop.classList.remove('over'));
  drop.addEventListener('drop', e => {
    e.preventDefault(); drop.classList.remove('over');
    if ([...e.dataTransfer.items].some(i => i.webkitGetAsEntry?.()?.isDirectory)) return toast('Para subir una carpeta, usa «Una carpeta» o comprímela en un ZIP');
    start([...e.dataTransfer.files]);
  });
  drop.append(el('label', { className: 'check' }, sound, 'Extraer también el audio de los vídeos'));
  return [drop];
}

// --- Imports --------------------------------------------------------------------------------------------

const days = t => Math.floor((Date.now() / 1000 - t) / 86400);
function forgottenBlock(link) {
  const f = state.forgotten;
  return f?.count > 0 && el('p', { className: 'card' }, `${count(f.count, 'álbum lleva', 'álbumes llevan')} más de una semana en espera, y ${f.count === 1 ? 'ocupa' : 'ocupan'} ${room(f.size)} en Home Assistant. `,
    link ? el('a', { href: '#importaciones' }, 'Revisar') : (f.count === 1 ? 'Impórtalo o descártalo. No se borra solo, porque puede ser la única copia.' : 'Impórtalos o descártalos. No se borran solos, porque pueden ser la única copia.'));
}

// The covers of what has been uploaded. Of what has ended there is none left.
function importArt(i) {
  const none = () => el('div', { className: 'art noart', 'aria-hidden': 'true' }, '♪');
  if (i.state !== 'waiting') return none();
  const img = el('img', { className: 'art', src: `api/imports/${i.id}/cover?v=${i.version || 0}`, alt: '', loading: 'lazy' });
  img.addEventListener('error', () => img.replaceWith(none()));
  return img;
}
const SHORT = { duplicate: '¿Repetido?', several_editions: 'Varias ediciones', not_found: 'Sin encontrar', low_similarity: '¿Cuál es?', tracks_differ: 'No coincide del todo', missing_data: 'Faltan datos', service_down: 'Sin respuesta' };
let queued = '';
async function drawQueue() {
  const all = await api('imports'), now = JSON.stringify([all.map(i => [i.id, i.state, i.reason, i.title]), chosen, state.forgotten]);
  if (now === queued && $('queue').firstChild) return;
  queued = now;
  if (all.filter(i => i.state === 'waiting').length !== state.waiting) poll();
  const line = i => el('li', {}, el('a', { className: 'album', href: `#importacion/${i.id}`, ...(i.id === chosen && { 'aria-current': 'true' }) }, importArt(i),
    el('span', { className: 'what' }, el('strong', {}, i.title || 'Álbum recién subido'), el('span', { className: 'facts' }, `${i.user_name}, ${date(i.created)}${i.state === 'waiting' && days(i.updated) >= 7 ? `. Lleva ${days(i.updated)} días en espera` : ''}`)),
    el('span', { className: `tag ${{ waiting: 'warn', rejected: 'bad', done: 'good' }[i.state] || ''}` }, i.state === 'waiting' && SHORT[i.reason] || STATES[i.state] || i.state)));
  const block = (title, states) => { const some = all.filter(i => states.includes(i.state));
    return some.length ? [el('h2', { className: 'part' }, `${title} (${some.length})`), el('ul', { className: 'rows' }, some.map(line))] : []; };
  $('queue').replaceChildren(...[forgottenBlock(), !all.length && el('p', { className: 'soft' }, 'Todavía no se ha importado nada.'),
    block('Necesitan tu decisión', ['waiting']), block('En marcha', ['queued', 'ready', 'undoing', 'joining', 'discarding']), block('Terminadas', ['done', 'rejected'])].flat().filter(Boolean));
}
// Beside the list, while none is open.
const importHome = () => [el('h1', {}, state.can_write ? 'Añadir música' : 'Importaciones'),
  state.can_write && el('p', {}, 'Sube un álbum desde la izquierda. Se identificará solo. Si hay dudas, quedará en espera para que elijas: nada se decide sin ti.'), el('p', { className: 'soft' }, 'Elige una subida de la lista para ver cómo está.')];

// Videos are not songs.
const amount = (i, n) => i.films?.length || i.tracks[0]?.video ? files(n) : songs(n);

// Songs that seem to be there already, or the button to add the uploaded ones.
function addButton(i, action, key, target, text, warning, send) {
  const repeated = i.clashes?.target === target ? i.clashes.songs : [];
  const total = i.tracks.length + (i.films?.length || 0), left = total - repeated.length;
  const go = skip => { if (confirm(warning(amount(i, skip ? left : total)) + (skip ? ' Las repetidas se descartarán.' : ''))) send('decide', { action, [key]: target, skip }, 'En cola'); };
  if (!repeated.length) return el('button', { onclick: () => go(false) }, text);
  return el('div', {}, el('ul', { className: 'small warn' }, repeated.map(r => el('li', {}, `${r.name}: ya está «${r.with}»`))),
    left > 0 && el('button', { onclick: () => go(true) }, `Añadir solo las que faltan (${left})`));
}

function partsBlock(i, send) {
  return el('div', { className: 'card' }, el('strong', {}, 'Hay otra parte de este álbum en espera'),
    i.parts.map(o => el('div', { style: 'margin-top:12px' }, el('a', { href: `#importacion/${o.id}` }, o.title),
      el('div', { className: 'soft small' }, `${files(o.tracks)}. ${o.user_name}, ${date(o.created)}`),
      el('div', { style: 'margin-top:8px' }, addButton(i, 'join', 'into', o.id, 'Unir las dos partes',
        n => `Se pasarán ${n} al otro álbum en espera, y se volverá a buscar el álbum. ¿Unir?`, send)))));
}

function duplicateBlock(i, changed) {
  const first = i.tracks[0], total = i.tracks.length, all = total + (i.films?.length || 0), one = i.duplicates.length === 1;
  const picks = new Map(), mine = { tracks: first.video ? 0 : total, year: first.year, format: [...new Set(i.tracks.map(t => t.format))], bitrate: first.bitrate, bitdepth: first.bitdepth, samplerate: first.samplerate };
  const row = (name, a, b) => el('tr', {}, el('th', {}, name), el('td', { className: String(a) === String(b) ? '' : 'strong' }, a ?? 'Sin datos'), el('td', { className: String(a) === String(b) ? '' : 'strong' }, b ?? 'Sin datos'));
  const table = d => el('table', { className: 'versus' }, el('thead', {}, el('tr', {}, el('th', {}, 'Dato'), el('th', {}, 'Has subido'), el('th', {}, one ? 'Ya está' : `${d.albumartist} - ${d.album}`))),
    el('tbody', {}, row('Canciones', mine.tracks, d.tracks), row('Calidad', quality(mine) || null, quality(d) || null), row('Año', mine.year || null, d.year || null), row('Carpeta', 'Sin decidir', el('span', { className: 'pre' }, d.path || 'Varias'))));
  const option = (pick, text, note, off) => {
    const box = el('input', { type: 'radio', name: 'both', disabled: Boolean(off), onchange: changed });
    picks.set(box, pick);
    return el('label', { className: `choice ${off ? 'off' : ''}` }, box, el('div', {}, el('strong', {}, text), el('div', { className: 'soft small pre' }, note)));
  };
  const of = d => one ? '' : ` «${d.album}»${d.year ? ` (${d.year})` : ''}`;
  const node = el('fieldset', {}, el('legend', {}, 'El que ya está'),
    i.duplicates.map(d => {
      if (d.folders !== 1) return el('p', { className: 'soft small' }, `${one ? 'El que ya está' : `«${d.album}»`} ocupa varias carpetas: no se puede completar.`);
      const repeated = i.clashes?.target === d.path ? i.clashes.songs : [], left = all - repeated.length;
      return [option({ complete: d, skip: repeated.length > 0, n: left }, `Completarlo${of(d)}${repeated.length && left ? `, solo con las que faltan (${left})` : ''}`,
        left ? repeated.length ? 'Las repetidas se descartarán.' : 'Tus canciones se añaden a su carpeta. Las que ya están no cambian.' : 'Todas tus canciones están ya: no hay nada que añadir.', !left),
      repeated.length > 0 && el('ul', { className: 'small warn' }, repeated.map(r => el('li', {}, `${r.name}: ya está «${r.with}»`)))];
    }), option({ keep: true }, one ? 'Conservar los dos' : 'Conservarlos todos', 'El nuevo va a otra carpeta. Lo que ya está no cambia.'),
    i.duplicates.filter(d => state.manages && d.folders === 1 && d.path).map(d => option({ replace: d }, `Sustituirlo${of(d)}`, 'El de ahora va entero a la papelera. Podrás deshacerlo mientras no se vacíe.')));
  return { tables: i.duplicates.map(table), node, picked: () => [...picks].find(([box]) => box.checked)?.[1] };
}

async function importScreen(id) {
  const i = await api(`imports/${id}`);
  const wait = i.state === 'waiting', out = [back('#importaciones', state.can_write ? 'Añadir' : 'Importaciones', 'list'), el('div', { className: 'head top' }, importArt(i), el('div', {}, el('h1', {}, i.title || 'Álbum recién subido'),
    el('p', { className: 'soft small' }, `${i.joined ? 'Unido a otro' : STATES[i.state]} · Lo subió ${i.user_name}, ${date(i.created)}`)))];
  const only = i.tracks?.[0]?.video, uploaded = [...(i.tracks || []), ...(i.films || [])];
  if (i.reason) out.push(el('p', { className: wait ? 'banner' : i.reason === 'changed_since' ? 'bad' : '' }, wait && icon('warn'), el('span', {}, only && i.reason === 'missing_data' ? 'Faltan el artista o el álbum. Escríbelos en «Corregir los datos».' : REASONS[i.reason] || i.reason, wait && ' La biblioteca no cambia hasta que decidas.')));
  if (i.message) out.push(el('p', { className: 'pre bad' }, i.message));
  if (i.folder) out.push(el('p', {}, 'Guardado en ', el('span', { className: 'pre' }, i.folder)));
  if (i.cover_from) out.push(el('p', { className: 'soft small' }, i.cover_from === 'fanart.tv' ? fromFanart() : `Carátula de ${i.cover_from}`));

  if (i.reason === 'service_down') out.push(el('p', { className: 'soft' }, `Suele ser porque está saturado, y no es un fallo de tu instalación ni de los archivos. ${i.state === 'queued' ? 'Se está volviendo a intentar.' : i.again ? `Se volverá a intentar solo a las ${new Date(i.again * 1000).toLocaleTimeString('es', { hour: '2-digit', minute: '2-digit' })}. Mientras tanto puedes salir de esta página, o decidir tú qué hacer.` : 'Por ahora no se volverá a intentar solo. Pulsa «Repetir la búsqueda» dentro de un rato, o decide tú qué hacer.'}`));
  if (i.state === 'done' && i.extracted?.length) out.push(el('p', {}, `Audio extraído de ${count(i.extracted.length, 'vídeo', 'vídeos')}. Está junto a ellos.`));
  if (i.state === 'done' && i.not_extracted?.length) out.push(el('div', { className: 'card warned' }, el('strong', {}, 'No se ha podido extraer el audio de estos vídeos'), el('ul', { className: 'small' }, i.not_extracted.map(x => el('li', {}, `${x.name}: ${EDIT_REASONS[x.reason] || EDIT_REASONS.failed}`))), el('p', { className: 'soft small' }, 'Los vídeos sí se han importado.')));
  if (i.damaged?.length) out.push(el('div', { className: 'card warned' }, el('strong', {}, i.state === 'done' ? 'Estos vídeos no se han importado' : 'Estos vídeos no se importarán'), el('ul', { className: 'small' }, i.damaged.map(x => el('li', { className: 'pre' }, x)))));
  if (i.extract && i.state !== 'done' && uploaded.some(t => t.video)) out.push(el('p', { className: 'soft small' }, 'Al importar se extraerá también el audio de los vídeos.'));

  const send = async (path, body, text) => {
    try { await post(`imports/${id}/${path}`, { version: i.version, ...body }); toast(text); } catch (e) { toast(e.message); }
    poll(); render();
  };
  if ((i.replaced ? state.manages : state.can_write) && i.state === 'done') out.push(el('div', { className: 'row' }, el('button', { className: 'danger', onclick: () => {
    if (confirm('Los archivos de esta subida saldrán de la biblioteca y volverán a la lista de espera. ¿Deshacer la importación?')) send('undo', {}, 'Se está deshaciendo');
  } }, 'Deshacer la importación')));

  if (i.joined) out.push(el('p', {}, 'Sus canciones están ahora en ', el('a', { href: `#importacion/${i.joined}` }, 'el otro álbum en espera')));

  const waiting = i.state === 'waiting' && state.can_write;
  if (i.parts?.length && waiting) out.push(partsBlock(i, send));
  let refresh = () => {};
  const same = i.duplicates?.length && waiting ? duplicateBlock(i, () => refresh()) : null;
  if (same) out.push(...same.tables);
  const candidates = i.candidates || [];
  const editions = i.state === 'waiting' && candidates.length > 0 && el('fieldset', {}, el('legend', {}, same ? `Edición del que has subido (${candidates.length})` : count(candidates.length, 'edición encontrada', 'ediciones encontradas')), candidates.map(c => {
    const facts = [c.year, country(c.country), c.label, c.media, c.discs > 1 && `${c.discs} discos`, songs(c.track_count), c.catalognum].filter(Boolean).join(', ');
    const differences = c.differences.map(d => d in DIFFERENCES ? DIFFERENCES[d] : d).filter(Boolean).join(', ');
    return el(waiting ? 'label' : 'div', { className: 'choice' },
      waiting && el('input', { type: 'radio', name: 'release', value: c.release, onchange: () => refresh(), checked: i.chosen.release ? i.chosen.release === c.release : candidates.length === 1 }),
      el('div', {}, el('strong', {}, `${c.artist} - ${c.album}`), c.disambiguation && ` (${c.disambiguation})`, el('div', {}, facts),
        el('div', { className: 'soft small' }, `Parecido: ${Math.floor(c.similarity * 100)} %. `, differences && `Diferencias: ${differences}. `, source(c)),
        c.missing.length > 0 && el('div', { className: 'warn small' }, `Faltan: ${c.missing.slice(0, 6).join(', ')}${c.missing.length > 6 ? '…' : ''}`),
        c.extra.length > 0 && el('div', { className: 'warn small' }, `Sobran: ${songs(c.extra.length)}`)));
  }));
  if (same || editions) out.push(el('div', { className: 'two' }, same?.node, editions));
  let bar;
  if (waiting) {
    const release = () => document.querySelector('input[name=release]:checked')?.value;
    // What to do with the one that is already there, or null if it is not known yet.
    const both = () => {
      if (!same) return {};
      const picked = same.picked();
      if (!picked) { toast(`Elige antes qué hacer con el que ya está: completarlo, conservar los dos${state.manages ? ' o sustituirlo' : ''}`); document.querySelector('input[name=both]:enabled').focus(); return null; }
      if (picked.complete) { toast('Has marcado «Completarlo». Para importarlo aparte, elige otra opción.'); return null; }
      if (picked.keep) return { keep_both: true };
      const old = picked.replace;
      return confirm(`«${old.path}»${old.tracks ? `, con ${songs(old.tracks)},` : ''} irá a la papelera, y en la biblioteca quedará el que has subido, con ${amount(i, uploaded.length)}. ${PLAYLISTS} ¿Sustituir?`) ? { replace: old.path } : null;
    };
    const choose = body => { const extra = both(); if (extra) send('decide', { ...body, ...extra }, 'En cola para importar'); };
    const complete = p => { if (confirm(`Se añadirán ${amount(i, p.n)} a la carpeta «${p.complete.path}». Las que ya están no cambian.${p.skip ? ' Las repetidas se descartarán.' : ''} ¿Completar el álbum?`)) send('decide', { action: 'complete', path: p.complete.path, skip: p.skip }, 'En cola'); };
    const asIs = () => choose({ action: 'as_is' });
    const go = el('button', { className: 'main', onclick: () => { const p = same?.picked(); if (p?.complete) complete(p); else if (candidates.length) choose({ action: 'candidate', release: release() }); else asIs(); } });
    const discard = () => { if (confirm(i.undone ? 'El álbum quedará en la papelera de la biblioteca, por si hay que recuperarlo. ¿Descartar?' : 'Se borrarán los archivos que has subido. La biblioteca no cambia. ¿Descartar?')) send('decide', { action: 'discard' }, 'Descartado').then(() => { location.hash = '#importaciones'; }); };
    const others = [i.tracks && candidates.length > 0 && ['tag', 'Importar con sus etiquetas', asIs], i.tracks && ['edit', 'Corregir los datos', `#corregir/${id}`], ['trash', 'Descartar', discard, true]].filter(Boolean);
    const buttons = others.map(([, text, to, danger]) => typeof to === 'string' ? el('a', { className: 'button wide', href: to }, text) : el('button', { className: `wide ${danger ? 'danger' : ''}`, onclick: to }, text));
    bar = el('div', { className: 'row actions' }, go, buttons, moreButton('Más opciones', others, { className: 'narrow', text: 'Más opciones' }));
    refresh = () => {
      const p = same?.picked(), full = Boolean(p?.complete);
      if (editions) editions.hidden = full;
      if (candidates.length && i.tracks) buttons[0].disabled = full;
      go.disabled = same && !p || !full && candidates.length > 0 && !release() || !full && !candidates.length && !i.tracks;
      go.textContent = same && !p ? 'Elige una opción' : full ? 'Completar el álbum' : candidates.length ? release() ? 'Importar esta edición' : 'Elige una edición' : only ? 'Importar los vídeos' : 'Importar con sus etiquetas';
    };
    const link = el('input', { type: 'text', placeholder: linkText(), 'aria-label': linkText() });
    if (!only) out.push(el('details', { open: !candidates.length && !same }, el('summary', {}, 'Buscar otra edición o pegar un enlace'), el('div', { className: 'row' }, link, el('button', { onclick: () => link.value.trim() && send('decide', { action: 'search', release: link.value }, 'Buscando') }, 'Buscar este enlace'),
      el('button', { onclick: () => send('decide', { action: 'search' }, 'Buscando') }, 'Repetir la búsqueda'))));
  }
  if (i.tracks?.length) out.push(el('h2', {}, 'Archivos subidos'), el('div', { className: 'scroll' }, el('table', { className: 'files' },
    el('thead', {}, el('tr', {}, ['N.º', 'Título', 'Artista', 'Calidad', 'Duración'].map(heading))),
    el('tbody', {}, uploaded.map(t => el('tr', {}, el('td', { className: 'num' }, t.track || ''), el('td', {}, t.title || t.name, t.video && el('div', { className: 'soft small mark' }, icon('video'), `Vídeo ${t.name.split('.').pop().toUpperCase()}`)), el('td', {}, t.artist || ''),
      el('td', {}, t.video ? '' : quality(t)), el('td', { className: 'num' }, time(t.length))))))));
  if (i.ignored?.length) out.push(el('p', { className: 'soft small pre' }, `No se guardan: ${i.ignored.join(', ')}`));
  if (['queued', 'ready', 'undoing', 'joining', 'discarding'].includes(i.state)) { const mine = shown; setTimeout(() => { if (mine === shown) render(true); }, 2000); }
  if (bar) { out.push(bar); setTimeout(() => refresh()); }
  drawQueue().catch(() => {});
  return out;
}

const ACTIONS = { imported: 'Importado', undo_failed: 'No se ha podido deshacer', completed: 'Álbum completado', joined: 'Partes unidas', undone: 'Importación deshecha', discarded: 'Descartado', rejected: 'Rechazado',
  genre_created: 'Género creado', genre_changed: 'Género cambiado', genre_undone: 'Cambio de género deshecho', genre_failed: 'Género sin cambiar', level: 'Permiso cambiado', edited: 'Editado', converted: 'Convertido', conversion_undone: 'Conversión deshecha', convert_failed: 'Sin convertir', settings: 'Configuración', edit_undone: 'Cambio deshecho', edit_failed: 'Cambio sin hacer',
  // Of 0.1.0.dev9, that could send it as a notice.
  notified: 'Aviso enviado', notify_failed: 'Aviso sin confirmar', folder_created: 'Carpeta creada', folder_moved: 'Carpeta movida', video_renamed: 'Extensión cambiada', folder_deleted: 'Carpeta vacía borrada', trashed: 'A la papelera', song_repaired: 'Canción reparada', song_replaced: 'Canción sustituida', song_trashed: 'Canción a la papelera', playlists_left: 'Listas de Music Assistant sin poner al día', copied: 'Copia hecha', copy_failed: 'Copia sin hacer', restored: 'Restaurado', restore_undone: 'Restauración deshecha', restore_failed: 'Restauración parada', purged: 'Borrado definitivamente', braked: 'Cambios detenidos', released: 'Cambios permitidos de nuevo' };

async function historyScreen() {
  const [all, { now }] = await Promise.all([api('history'), api('queue')]);
  { const mine = shown; setTimeout(() => { if (mine === shown) render(true); }, now.length ? 2000 : 15000); }
  for (const h of all) if (h.action === 'level') h.detail = JSON.parse(h.detail).map(l => LEVELS[l]).join(' → ');
  const size = state.undo?.size || 0, room = size < 1048576 ? `${Math.ceil(size / 1024)} KB` : `${Math.round(size / 1048576)} MB`;
  return [el('h1', {}, 'Historial'), el('p', { className: 'soft small' }, `Los cambios se pueden deshacer durante ${state.undo?.days} días. Lo guardado para ello ocupa ${room}.`),
    now.length > 0 && [jobs(now), all.length > 0 && el('h2', {}, 'Terminado')],
    all.length ? el('ul', { className: 'list' }, all.map(h => el('li', {}, el(h.ref ? 'a' : 'div', { className: 'entry', ...(h.ref && { href: `#${h.ref}` }) },
    el('div', {}, h.title || '', el('div', { className: 'soft small pre' }, h.detail || '')),
    el('div', {}, ACTIONS[h.action] || h.action, el('div', { className: 'soft small' }, `${h.user_name || ''}, ${date(h.at)}`)))))) : !now.length && el('p', { className: 'soft' }, 'Aún no hay cambios.')].flat();
}

// --- The queue: what is being done, from any screen --------------------------------------------------------

const CHANGES = { genre: 'Cambio de género', edit: 'Cambio de datos', convert: 'Conversión', suffix: 'Cambio de extensión', repair: 'Reparación', swap: 'Sustitución', bin: 'A la papelera', restore: 'Restauración', delete: 'A la papelera', retire: 'A la papelera', move: 'Mover una carpeta', create: 'Carpeta nueva', purge: 'Vaciar la papelera',
  import: 'Importación', compare: 'Revisión de una copia' };
const UNITS = { album: ['álbum', 'álbumes'], song: ['canción', 'canciones'], part: ['parte', 'partes'], file: ['archivo', 'archivos'] };
const hour = t => new Date(t * 1000).toDateString() === new Date().toDateString() ? new Date(t * 1000).toLocaleTimeString('es', { hour: '2-digit', minute: '2-digit' }) : date(t);
const asked = c => [c.user_name, c.at && hour(c.at)].filter(Boolean).join(', ');
const progressOf = c => c.done === null || c.done === undefined ? '' : !c.total ? `${c.done} archivos revisados` : c.unit === 'byte' ? `${room(c.done)} de ${room(c.total)}` : `${c.done} de ${count(c.total, ...UNITS[c.unit])}`;
const whyStopped = c => c.held ? 'Detenido por seguridad: eran muchos cambios en poco tiempo. Un administrador de Home Assistant tiene que revisarlo.'
  : c.message ? `${c.message.replace(/\.$/, '')}.` : EDIT_REASONS[c.reason] || REASONS[c.reason] || (c.kind === 'read' ? 'No se ha podido leer. Se volverá a intentar.' : 'Se volverá a intentar.');

function jobRow(c, first = true) {
  const what = c.state === 'undoing' ? `Deshacer: ${(CHANGES[c.kind] || 'cambio').toLowerCase()}` : c.state === 'discarding' ? 'Descartar' : CHANGES[c.kind];
  const far = progressOf(c), told = c.blocked || c.reason ? whyStopped(c) : c.begun && c.current ? `${first ? 'Ahora' : 'A continuación'}: ${c.current}` : '';
  return el('li', {}, el(c.ref ? 'a' : 'div', { className: 'job', ...(c.ref && { href: `#${c.ref}` }) },
    el('div', {}, el('strong', {}, c.title || 'Sin título'), far && c.begun && el('span', { className: 'soft small num' }, far)),
    c.begun && c.total > 0 && el('progress', { max: c.total, value: Math.min(c.done || 0, c.total), 'aria-label': 'Progreso' }),
    told && el('div', { className: c.blocked ? 'warn small' : 'soft small' }, told),
    el('div', { className: 'soft small' }, [what, !c.begun && c.total > 0 && c.unit !== 'byte' && count(c.total, ...UNITS[c.unit]), asked(c)].filter(Boolean).join('. '))));
}
// The first one is what is being done. A long one that lets the others go first has not stopped.
function jobs(now) {
  const stopped = now.filter(c => c.blocked), going = now.filter((c, n) => !c.blocked && (c.begun || c === now.find(x => !x.blocked)));
  const next = now.filter(c => !stopped.includes(c) && !going.includes(c));
  return [['Parado', stopped], ['En marcha', going], ['Después', next]].filter(([, list]) => list.length).map(([text, list]) => [el('h2', {}, text), el('ul', { className: 'list' }, list.map((c, n) => jobRow(c, n === 0)))]);
}
const pastRow = h => el('li', {}, el(h.ref ? 'a' : 'div', { className: 'job', 'data-key': h.key || '', ...(h.ref && { href: `#${h.ref}` }) },
  el('div', {}, el('strong', {}, h.title || 'Sin título'), icon({ done: 'check', cancelled: 'close' }[h.outcome] || 'warn')),
  h.outcome === 'partial' && el('div', { className: 'warn small' }, 'Solo se ha hecho una parte. ', h.detail), ['failed', 'cancelled'].includes(h.outcome) && (h.detail || h.reason) && el('div', { className: h.outcome === 'failed' ? 'warn small pre' : 'soft small' }, h.detail || EDIT_REASONS[h.reason] || REASONS[h.reason]),
  el('div', { className: 'soft small' }, `${h.outcome === 'cancelled' ? 'Cancelado' : ACTIONS[h.action] || h.action}. ${asked(h)}`)),
  h.key && el('button', { className: 'got', 'data-key': h.key, 'aria-label': `Entendido: quitar el aviso de ${h.title || 'este cambio'}`, onclick: () => accept([h.key]) }, 'Entendido'));
// It is only not told any more: the history keeps it.
async function accept(keys) {
  try { await post('queue/accept', { keys }); } catch (e) { return toast(e.message); }
  await poll();
}

// Up to where the person has seen what could not be done, here or in another device.
const seen = { at: 0, get: () => Math.max(seen.at, work.seen || 0), set: at => { seen.at = at; api('queue/seen', { method: 'POST', body: JSON.stringify({ at }) }).catch(() => { /* only while this page is open */ }); } };
let work = { now: [], recent: [], failed: [], last: null }, box = null, drawn = '', pressed = false, ended = 0, asking = 0, answered = 0, soonTimer, endTimer;

const ring = (() => {
  const space = 'http://www.w3.org/2000/svg', svg = document.createElementNS(space, 'svg');
  svg.setAttribute('viewBox', '0 0 36 36'); svg.setAttribute('aria-hidden', 'true');
  for (const name of ['track', 'part']) { const c = document.createElementNS(space, 'circle'); for (const [k, v] of Object.entries({ class: name, cx: 18, cy: 18, r: 15, pathLength: 100 })) c.setAttribute(k, v); svg.append(c); }
  return el('button', { id: 'activity', className: 'round plain', hidden: true, 'aria-haspopup': 'dialog', onclick: () => openJobs() }, svg, el('span', { 'aria-hidden': 'true' }));
})();
const broken = () => !state.worker || Boolean(state.stuck) || Boolean(state.library && !state.library.ok);
const missed = () => work.failed.filter(f => f.at > seen.get());

function drawRing() {
  const { now } = work, bad = missed().length > 0 || now.some(c => c.blocked) || now.length > 0 && broken(), done = !bad && !now.length && Date.now() < ended;
  const first = now.find(c => !c.blocked), measured = first?.total > 0, part = done || bad && !first ? 100 : measured ? Math.max(4, 100 * (first.done || 0) / first.total) : 28;
  const show = Boolean(bad || done || now.length);
  if (!show && document.activeElement === ring) main.focus({ preventScroll: true });
  ring.hidden = !show; ring.className = `round plain ${bad ? 'bad' : done ? 'done' : measured ? '' : 'spin'}`;
  document.body.classList.toggle('busy', !ring.hidden);
  ring.querySelector('.part').style.strokeDashoffset = 100 - part;
  const text = bad ? '!' : done ? '' : now.length > 99 ? '99+' : String(now.length), label = ring.lastChild;
  if (done) { if (!label.querySelector('svg')) label.replaceChildren(icon('check')); } else if (label.textContent !== text || label.querySelector('svg')) label.textContent = text;
  const says = [bad && (now.length ? 'Hay cambios parados' : 'Hay un cambio que no se ha hecho'), done ? 'Cambios terminados' : now.length > 0 && `${count(now.length, 'cambio por terminar', 'cambios por terminar')}${!bad && measured && first.begun ? `. Ahora, ${progressOf(first)}` : ''}`].filter(Boolean).join('. ');
  ring.setAttribute('aria-label', `${says}. Ver la cola`); ring.title = says;
  const aloud = bad ? says.split('. ')[0] : done ? 'Cambios terminados' : ''; if ($('said').textContent !== aloud) $('said').textContent = aloud; // not each step
}
// The last album that somebody has imported.
let latestDrawn = '';
function drawLatest() {
  const a = state.latest, node = $('latest'), now = JSON.stringify([a, state.edited]);
  if (now === latestDrawn) return;
  latestDrawn = now; node.hidden = !a;
  if (!a) return node.replaceChildren();
  const title = a.album || 'Sin título', says = `Último añadido: ${title}${a.albumartist ? `, de ${a.albumartist}` : ''}`;
  node.href = `#album/${a.id}`; node.title = says; node.setAttribute('aria-label', says);
  node.replaceChildren(art(a), el('span', {}, el('span', { className: 'soft small' }, 'Último añadido'), el('strong', {}, title)));
}
// On a telephone, the screens with a way back have no other bar.
function placeRing() {
  const bar = !wide.matches && document.body.classList.contains('inner') && main.querySelector('.back'), focused = document.activeElement === ring;
  if (bar ? ring.parentNode === bar : ring.parentNode === $('top')) return;
  if (bar) bar.append(ring); else $('top').insertBefore(ring, $('add'));
  if (focused) ring.focus();
}

function drawJobs() {
  if (!box || pressed) return; // what is being pressed must still be there when it is let go
  const now = JSON.stringify([work, broken(), $('notice').textContent]);
  if (now === drawn) return;
  drawn = now;
  const rows = [...box.querySelectorAll('.job, h2')], key = r => r.matches('h2') ? r.textContent : `${r.getAttribute('href')} ${r.dataset.key || ''}`, links = () => [...box.querySelectorAll('a, button')];
  const ofLink = a => a.getAttribute('href') || a.dataset.key;
  const at = links().indexOf(document.activeElement), to = at >= 0 && ofLink(links()[at]), y = box.scrollTop;
  const { failed, recent } = work, old = recent.filter(r => !failed.some(f => f.id !== null && f.id === r.id));
  const fresh = el('div', {}, el('div', { className: 'title' }, el('h1', {}, 'Cola'), el('button', { className: 'round plain', 'aria-label': 'Cerrar', onclick: () => box.close() }, icon('close'))),
    ...[broken() && !$('notice').hidden && el('p', { className: 'warn small' }, $('notice').textContent), jobs(work.now), !work.now.length && el('p', { className: 'soft' }, 'No hay nada pendiente.'),
      failed.length > 0 && [el('h2', {}, 'No se ha podido'), el('ul', { className: 'list' }, failed.map(pastRow)), failed.length > 1 && el('button', { className: 'got', onclick: () => accept(failed.map(f => f.key)) }, 'Quitar todos los avisos')],
      old.length > 0 && [el('h2', {}, 'Terminado hace poco'), el('ul', { className: 'list' }, old.map(pastRow))]].flat(9).filter(Boolean),
    el('a', { className: 'button', href: '#historial' }, 'Ver el historial'));
  // If only the numbers have changed, the rows stay, and so does the focus.
  const news = [...fresh.querySelectorAll('.job, h2')];
  if (rows.length && !broken() && !box.querySelector(':scope > .warn') && news.length === rows.length && news.every((r, n) => key(r) === key(rows[n]))) { news.forEach((r, n) => rows[n].replaceChildren(...r.childNodes)); return; }
  box.replaceChildren(...fresh.childNodes);
  for (const a of box.querySelectorAll('a')) a.addEventListener('click', () => box.close());
  box.scrollTop = y;
  (links().find((a, n) => to && ofLink(a) === to && (n === at || !links().some((b, m) => m === at && ofLink(b) === to))) || box.querySelector('button')).focus({ preventScroll: true });
  if (missed().length) { seen.set(Math.max(...work.failed.map(f => f.at))); drawRing(); }
}
function openJobs() {
  drawn = '';
  box = el('dialog', { className: 'sheet jobs', 'aria-label': 'Cola de cambios', onclose: () => { box.remove(); box = null; if (ring.isConnected && !ring.hidden) ring.focus({ preventScroll: true }); }, onpointerdown: () => { pressed = true; }, onclick: x => { if (x.target === box) box.close(); } });
  document.body.append(box); box.showModal(); drawJobs(); soon();
}

async function pollQueue(mine) {
  const got = await api('queue');
  if (mine < answered) return; // a newer one came first
  const before = work, news = got.recent.filter(r => before.last !== null && r.id > before.last);
  work = got;
  // Only what the history says that was done: what is not there any more may have failed, or been cancelled.
  const well = news.length ? news.every(r => r.outcome === 'done') && (before.now.length || news.some(r => r.mine)) : before.now.length && before.now.every(c => c.kind === 'read');
  if (!got.now.length && well) { ended = Date.now() + 4000; clearTimeout(endTimer); endTimer = setTimeout(drawRing, 4100); }
}
// Right after asking for something, without waiting for the next look.
function soon() { clearTimeout(soonTimer); soonTimer = setTimeout(poll, 100); }
for (const name of ['pointerup', 'pointercancel']) addEventListener(name, () => { if (pressed) setTimeout(() => { pressed = false; drawJobs(); }, 50); });

// --- Screens ---------------------------------------------------------------------------------------------

const SECTIONS = { biblioteca: 'Biblioteca', importaciones: 'Añadir', generos: 'Géneros', carpetas: 'Carpetas', copias: 'Copias', historial: 'Historial', espacio: 'Espacio', configuracion: 'Configuración', acerca: 'Acerca de' };
const OF = { album: 'biblioteca', editar: 'biblioteca', identificar: 'biblioteca', papelera: 'carpetas', restauracion: 'copias', subir: 'importaciones', importacion: 'importaciones', corregir: 'importaciones', cambio: 'historial', conversion: 'historial', formatos: 'biblioteca', problemas: 'biblioteca', reparacion: 'biblioteca', permisos: 'configuracion' };
let view = null;
async function render(quiet = false) {
  const mine = ++shown;
  const [path, text] = (location.hash.slice(1) || 'biblioteca').split('?'), args = new URLSearchParams(text);
  let [name, raw] = path.split('/'); const id = /^[0-9a-f]{1,32}$/.test(raw) ? raw : '0';
  if (!SECTIONS[name] && !OF[name]) name = 'biblioteca';
  const from = args.get('volver') || '', beside = /^cambio$/.test(name) && from.startsWith('album/'); // what is done with an album does not take its list away
  const section = beside ? 'biblioteca' : OF[name] || name, root = ['biblioteca', 'importaciones', 'subir'].includes(name);
  const now = section === 'biblioteca' && !['formatos', 'problemas', 'reparacion'].includes(name) ? 'library' : section === 'importaciones' ? 'add' : 'page', entered = now !== view;
  chosen = name === 'album' || name === 'identificar' || section === 'importaciones' ? raw || null : args.get('album') || (name === 'editar' ? from : from.split('/')[1]) || null;
  const body = document.body; view = body.dataset.view = now; body.dataset.name = name; body.classList.toggle('inner', !root && now !== 'page');
  $('section').textContent = section === 'importaciones' && !state.can_write ? 'Importaciones' : SECTIONS[section];
  for (const a of document.querySelectorAll('nav a')) a.getAttribute('href') === '#' + section ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current');
  told = null;
  if (now !== 'library') { body.classList.remove('finding', 'sifting'); for (const b of ['find', 'sift']) $(b).setAttribute('aria-expanded', 'false'); }
  if (now === 'library' && !quiet) openLibrary(args, name === 'biblioteca');
  if (now === 'add') { if (entered) drawBox(); drawQueue().catch(e => toast(e.message)); }
  let content;
  try {
    content = await ({ biblioteca: library, generos: () => raw ? genreChange(id) : genresScreen(), album: () => album(id), subir: importHome,
      carpetas: () => folderScreen(args), papelera: trashScreen, espacio: spaceScreen, identificar: () => lookupScreen(id, args),
      importaciones: importHome, importacion: () => importScreen(id), corregir: () => correctScreen(id),
      editar: () => editScreen(args), cambio: () => changeScreen(id, args), configuracion: settingsScreen, permisos: settingsScreen, formatos: formatsScreen, problemas: () => problemsScreen(args), reparacion: () => repairScreen(id), conversion: () => conversionScreen(id), copias: () => copiesScreen(args), restauracion: () => restoreScreen(id), acerca: aboutScreen, historial: historyScreen }[name])();
  } catch (e) { content = [!root && back(section === 'biblioteca' ? lastList : `#${section}`, SECTIONS[section]), el('p', { className: 'bad' }, e.message), e.body?.saving && el('p', {}, el('a', { href: `#${e.body.saving}` }, 'Ver cómo va')), el('button', { onclick: () => render() }, 'Volver a intentarlo')]; }
  if (mine !== shown) return;
  content = content.flat(3).filter(Boolean);
  if (now === 'page') body.classList.toggle('inner', Boolean(content[0].classList?.contains('back')));
  const y = main.scrollTop;
  const held = document.activeElement === ring;
  main.replaceChildren(...content); placeRing(); if (held) ring.focus();
  main.scrollTop = quiet ? y : places.get(location.hash) || 0;
  if (!quiet && !document.activeElement?.offsetParent) main.focus({ preventScroll: true }); // what had it is not there any more
  showPlaying();
}

// The library, if it is on the screen, follows what is being read and what others change.
let followed = null, followedAt = 0;
function follow(before) {
  const at = s => JSON.stringify([s.index?.at, !!(s.indexing || s.refresh), s.library?.readable, s.edited]);
  if (view === 'add') { drawQueue().catch(() => {}); if (before.can_write !== state.can_write) drawBox(); }
  if (!followed || at(followed) === at(state)) { followed ||= state; return; }
  // While a long change goes on, not at each of its parts: the lists are drawn again, and who is choosing would lose their place.
  if (work.now.length && at({ ...followed, edited: 0 }) === at({ ...state, edited: 0 }) && Date.now() - followedAt < 10000) return;
  followed = state; followedAt = Date.now();
  if (view !== 'library') { listed = null; return; }
  fillAlbums(loaded.albums); drawFilters().catch(() => {}); drawArtists().catch(() => {}); drawNotes();
  if (/^#?(biblioteca|$)/.test(location.hash.split('?')[0])) render(true);
}

async function poll() {
  try {
    const before = state, mine = ++asking, looked = pollQueue(mine).catch(() => {}), got = await api('status'); // without the queue, the rest goes on
    await looked;
    if (mine < answered) return; // a newer one came first
    answered = mine; state = got;
    state.can_write = state.level !== 'viewer'; state.manages = ['manager', 'admin'].includes(state.level);
    $('add').hidden = $('reread').hidden = !state.can_write; $('nav-add').textContent = state.can_write ? 'Añadir' : 'Importaciones'; $('free').textContent = state.free ? `${room(state.free)} libres` : '';
    $('nav-folders').hidden = $('nav-copies').hidden = $('nav-space').hidden = !state.manages; $('nav-people').hidden = state.level !== 'admin';
    const look = (state.newcomers || 0) + (state.terms?.length || 0); $('newcomers').hidden = !look; $('newcomers').textContent = look;
    $('count').hidden = $('waiting').hidden = !state.waiting; $('count').textContent = $('waiting').lastElementChild.textContent = state.waiting;
    const alerts = look + (state.waiting || 0); $('alerts').hidden = !alerts; $('alerts').textContent = alerts; $('alerts').setAttribute('aria-label', `${alerts} por revisar`);
    $('reread').disabled = reading(); $('reread').lastChild.textContent = reading() ? 'Leyendo la biblioteca…' : 'Volver a leer la biblioteca';
    const l = state.library;
    const some = state.brakes?.length, text = state.supervisor ? `Nadie puede administrar la aplicación: ${state.supervisor.version ? `el Supervisor de Home Assistant es el ${state.supervisor.version}, y` : 'no se sabe qué versión tiene el Supervisor de Home Assistant, y'} hace falta el 2026.10.4 o posterior. Actualízalo en Home Assistant.`
      : !state.worker ? 'El proceso que guarda los cambios no responde. Revisa el registro de la aplicación.'
      : l && !l.ok ? `No se puede importar ni editar: ${l.error}.${!l.readable && state.path ? ` La carpeta configurada es ${state.path.chosen}.${state.path.there.length ? ` En /media hay: ${state.path.there.join(', ')}.` : ''}` : ''}` : state.stuck ? 'Hay un cambio a medias que no se puede terminar, y hasta entonces no se guarda ningún otro. El detalle está en el registro de la aplicación.'
      : some ? 'Alguien ha pedido muchos cambios en poco tiempo y se han detenido. Revísalo en «Configuración».' : state.braked ? 'Has pedido muchos cambios en poco tiempo y se han detenido por seguridad. Un administrador de Home Assistant tiene que revisarlo.' : state.index?.error ? 'No se ha podido leer la biblioteca. Se volverá a intentar.' : state.manages && state.ma?.error ? `${state.ma.error}. Los cambios están guardados.` : state.copy_failed ? `La última copia completa no se ha terminado. ${state.copy_failed}.` : state.low ? `Queda poco espacio en Home Assistant: ${room(state.free)}. Mira en «Espacio» qué lo ocupa.`
      : state.terms?.length ? `Sigues usando ${state.terms.join(' y ')}, pero falta que aceptes sus condiciones en «Configuración».` : '';
    $('notice').textContent = text; $('notice').hidden = !text;
    drawReading(); drawLatest(); drawRing(); drawJobs();
    follow(before);
  } catch (e) { $('notice').textContent = e.message; $('notice').hidden = false; }
}

let place = location.hash, lastList = '#biblioteca';
// Where each screen, and each list, was when it was left. Who comes back goes on from there; the menu begins again.
const places = new Map(), lists = new Map();
let listY = 0;
$('albums').addEventListener('scroll', () => { if ($('albums').clientHeight) listY = $('albums').scrollTop; });
history.scrollRestoration = 'manual';

function openMenu(open) {
  $('menu').hidden = $('scrim').hidden = !open; $('where').setAttribute('aria-expanded', String(open));
  if (open) ($('menu').querySelector('[aria-current]') || $('menu').querySelector('a')).focus();
}
for (const node of document.querySelectorAll('[data-icon]')) node.prepend(icon(node.dataset.icon));
$('where').append(icon('down')); $('find').append(icon('search')); $('sift').append(icon('filter')); $('add').prepend(icon('plus')); placeRing();
$('where').addEventListener('click', () => openMenu($('menu').hidden));
$('scrim').addEventListener('click', () => openMenu(false));
addEventListener('keydown', e => { if (e.key === 'Escape' && !$('menu').hidden) { openMenu(false); $('where').focus(); } });
$('menu').addEventListener('focusout', e => { if (e.relatedTarget && !$('menu').contains(e.relatedTarget) && e.relatedTarget !== $('where')) openMenu(false); });
$('reread').addEventListener('click', async () => { openMenu(false); try { await post('index/refresh'); toast('Se volverá a leer la biblioteca. No cambia ningún archivo.'); } catch (e) { toast(e.message); } poll(); });
for (const [button, name] of [['find', 'finding'], ['sift', 'sifting']]) $(button).addEventListener('click', () => {
  const on = document.body.classList.toggle(name); $(button).setAttribute('aria-expanded', String(on));
  if (on && name === 'finding') $('search').focus();
});
{ let timer;
  const look = () => { clearTimeout(timer); if (view === 'library') changeQuery({ q: $('search').value.trim() }); else if ($('search').value.trim()) location.hash = hashOf({ q: $('search').value.trim() }); };
  $('search').addEventListener('input', () => { clearTimeout(timer); if (view === 'library') timer = setTimeout(() => { if (view === 'library') look(); }, 250); });
  $('search').addEventListener('keydown', e => { if (e.key === 'Enter') look(); }); }
for (const a of document.querySelectorAll('nav a')) a.addEventListener('click', () => {
  openMenu(false);
  const href = a.getAttribute('href');
  if (href !== '#biblioteca') { if (href === location.hash) main.scrollTop = 0; else restart = href; return; }
  if (href === location.hash) $('albums').scrollTop = 0; else restart = href;
});
let restart = null;
addEventListener('hashchange', () => {
  openMenu(false);
  if (location.hash === place) { restart = null; return; }
  if (editing && !confirm('Hay cambios sin guardar. ¿Salir sin guardarlos?')) { history.replaceState(null, '', place || '#biblioteca'); restart = null; return; }
  for (const box of document.querySelectorAll('dialog[open]')) box.close('');
  if (!main.querySelector(':scope > .bad')) places.set(place || '#biblioteca', main.scrollTop);
  if (view === 'library') lists.set(lastList, { y: listY, albums: loaded.albums });
  if (restart) { places.delete(restart); lists.set(restart, { y: 0, albums: 0 }); }
  restart = null; editing = false; place = location.hash; render();
});
wide.addEventListener('change', () => { placeRing(); drawNotes(); if (view === 'library' && document.body.dataset.name === 'biblioteca') render(true); });
addEventListener('beforeunload', e => { if (uploading || editing) e.preventDefault(); });
(function next() { setTimeout(async () => { if (!document.hidden) await poll(); next(); }, reading() || work.now.some(c => !c.held) ? 2000 : 10000); })();
addEventListener('visibilitychange', () => { if (!document.hidden) soon(); });
poll().then(() => render());
