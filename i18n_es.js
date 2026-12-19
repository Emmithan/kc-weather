// ---------- Español (beta) ----------
// Translates the page as it's drawn: section titles, buttons, labels, NWS forecast wording, days, months and the briefing.
// Phrases are matched as whole words, longest first; anything not in the list stays in English (technical sections mostly).
window.TW_ES = (() => {
  const P = {
    // --- sections
    "today's briefing": 'Resumen del día', 'phone alerts': 'Alertas en el teléfono', 'right now': 'Ahora mismo', 'what to wear': 'Qué ponerse',
    'radar & rain timing': 'Radar y horario de lluvia', 'rain totals: how much fell': 'Lluvia acumulada: cuánto cayó', '7-day forecast': 'Pronóstico de 7 días',
    'timberwolf forecast': 'Pronóstico Timberwolf', 'how sure are we?': '¿Qué tan seguros estamos?', 'best time to…': 'Mejor momento para…',
    'garden & lawn': 'Jardín y césped', 'sky tonight': 'El cielo esta noche', 'morning commute': 'Trayecto de la mañana',
    'air quality, uv & pollen': 'Calidad del aire, UV y polen', 'today vs. normal & records': 'Hoy vs. lo normal y récords', 'snow season': 'Temporada de nieve',
    'storm history': 'Historial de tormentas', 'storm mode': 'Modo tormenta', 'storm outlook: next 3 days': 'Perspectiva de tormentas: próximos 3 días',
    'model leaderboard': 'Clasificación de modelos', 'alerts for': 'Alertas para', 'soundings': 'Sondeos', 'what the models say': 'Lo que dicen los modelos',
    'how accurate have the models been here?': '¿Qué tan precisos han sido los modelos aquí?', 'forecast vs. reality: the last 24 hours': 'Pronóstico vs. realidad: las últimas 24 horas',
    'sky view: the next 48 hours over gardner & olathe': 'Vista del cielo: próximas 48 horas sobre Gardner y Olathe',
    'simulation: the next 24 hours, model by model': 'Simulación: próximas 24 horas, modelo por modelo', 'model scoreboard (average miss; lower is better)': 'Marcador de modelos (error promedio; menos es mejor)',
    'why timberwolf wx?': '¿Por qué Timberwolf Wx?', 'location': 'Ubicación', 'add a location': 'Agregar una ubicación', 'all soundings': 'Todos los sondeos',
    'five models, graded against real weather balloons and airport observations.': 'Cinco modelos, calificados contra globos meteorológicos y observaciones de aeropuertos reales.',
    // --- settings, menu, buttons
    'settings': 'Configuración', 'settings (alerts, units)': 'Configuración (alertas, unidades)', 'jump to': 'Ir a', 'back to top': 'Volver arriba', 'locations': 'Ubicaciones',
    'saved on this device only.': 'Se guarda solo en este dispositivo.', 'temperature units': 'Unidades de temperatura', 'display': 'Pantalla', 'theme': 'Tema', 'automatic': 'Automático', 'text size': 'Tamaño del texto', 'language': 'Idioma', 'normal': 'Normal', 'large': 'Grande', 'extra large': 'Muy grande',
    'install app': 'Instalar app', 'share': 'Compartir', 'listen': 'Escuchar', 'stop': 'Detener', 'share text': 'Compartir texto', 'copied': 'Copiado',
    'normal speed': 'Velocidad normal', 'slower': 'Más lento', 'faster': 'Más rápido', 'try again': 'Intentar de nuevo', 'what to do': 'Qué hacer', "what's new": 'Novedades',
    'turn on alerts': 'Activar alertas', 'turn off': 'Desactivar', 'save choices': 'Guardar cambios', 'show a test alert': 'Mostrar una alerta de prueba', 'got it': 'Entendido',
    'last 24 hours': 'Últimas 24 horas', '3 days': '3 días', '7 days': '7 días', '30 days': '30 días', 'banner location': 'Ubicación del aviso', 'notification icon': 'Ícono de notificación',
    'white wolf': 'Lobo blanco', 'black wolf': 'Lobo negro', 'warnings': 'Avisos', 'watches & advisories': 'Vigilancias y advertencias', 'morning briefing': 'Resumen matutino',
    'storm outlook heads-up': 'Aviso de perspectiva de tormentas', 'current conditions banner': 'Aviso de condiciones actuales', 'alerts are on for this device.': 'Las alertas están activadas en este dispositivo.',
    'phone alerts are on': 'Las alertas están activadas', 'covers': 'Cubre', 'and your saved cities': 'y tus ciudades guardadas', 'and your saved city': 'y tu ciudad guardada',
    'get alerts on this device, even when the app is closed.': 'Recibe alertas en este dispositivo, incluso con la app cerrada.', 'offline': 'Sin conexión',
    // --- right now / conditions
    'feels like': 'sensación térmica', 'wind': 'Viento', 'gusts': 'ráfagas', 'humidity': 'Humedad', 'dew pt': 'Punto de rocío', 'dew point': 'Punto de rocío', 'visibility': 'Visibilidad',
    'pressure': 'Presión', 'calm': 'Calma', 'observed': 'observado', 'updated': 'actualizado', 'high': 'máxima', 'low': 'mínima', 'normal high': 'máxima normal', 'normal low': 'mínima normal',
    'record high': 'máxima récord', 'record low': 'mínima récord', 'sunrise': 'Salida del sol', 'sunset': 'Puesta del sol', 'golden hour': 'Hora dorada', 'daylight': 'Luz del día',
    'moon': 'Luna', 'planets tonight': 'Planetas esta noche', 'rises': 'Sale', 'sets': 'Se pone', 'next full moon': 'Próxima luna llena', 'next new moon': 'Próxima luna nueva',
    'chance of precipitation': 'probabilidad de precipitación', 'rain/snow': 'lluvia/nieve', 'snow': 'nieve', 'rain': 'lluvia',
    // --- NWS forecast words (short forecasts)
    'sunny': 'Soleado', 'mostly sunny': 'Mayormente soleado', 'partly sunny': 'Parcialmente soleado', 'clear': 'Despejado', 'mostly clear': 'Mayormente despejado', 'fair': 'Despejado',
    'partly cloudy': 'Parcialmente nublado', 'mostly cloudy': 'Mayormente nublado', 'cloudy': 'Nublado', 'overcast': 'Cubierto', 'a few clouds': 'Algunas nubes',
    'slight chance': 'Ligera posibilidad de', 'chance of': 'probabilidad de', 'chance': 'Posibilidad de', 'likely': 'probable', 'light rain': 'lluvia ligera', 'heavy rain': 'lluvia fuerte', 'rain showers': 'chubascos',
    'showers': 'chubascos', 'showers and thunderstorms': 'chubascos y tormentas eléctricas', 'thunderstorms': 'tormentas eléctricas', 'thunderstorm': 'tormenta eléctrica',
    'light snow': 'nieve ligera', 'heavy snow': 'nieve fuerte', 'snow showers': 'chubascos de nieve', 'flurries': 'copos de nieve', 'blowing snow': 'ventisca', 'freezing rain': 'lluvia helada',
    'freezing drizzle': 'llovizna helada', 'sleet': 'aguanieve', 'wintry mix': 'mezcla invernal', 'rain and snow': 'lluvia y nieve', 'drizzle': 'llovizna', 'fog': 'niebla',
    'patchy fog': 'niebla dispersa', 'areas of fog': 'áreas de niebla', 'haze': 'calima', 'smoke': 'humo', 'windy': 'Ventoso', 'breezy': 'Con brisa', 'then': 'luego',
    'hot': 'Caluroso', 'cold': 'Frío', 'frost': 'escarcha', 'blizzard': 'ventisca',
    'wolf moon': 'Luna del Lobo', 'snow moon': 'Luna de Nieve', 'worm moon': 'Luna del Gusano', 'pink moon': 'Luna Rosa', 'flower moon': 'Luna de las Flores',
    'strawberry moon': 'Luna de Fresa', 'buck moon': 'Luna del Ciervo', 'sturgeon moon': 'Luna del Esturión', 'harvest moon': 'Luna de la Cosecha', "hunter's moon": 'Luna del Cazador',
    'beaver moon': 'Luna del Castor', 'cold moon': 'Luna Fría',
    // --- days & times
    'today': 'Hoy', 'tonight': 'Esta noche', 'tomorrow': 'Mañana', 'yesterday': 'Ayer', 'this afternoon': 'Esta tarde', 'this morning': 'Esta mañana', 'overnight': 'Madrugada',
    'monday': 'lunes', 'tuesday': 'martes', 'wednesday': 'miércoles', 'thursday': 'jueves', 'friday': 'viernes', 'saturday': 'sábado', 'sunday': 'domingo',
    'monday night': 'lunes por la noche', 'tuesday night': 'martes por la noche', 'wednesday night': 'miércoles por la noche', 'thursday night': 'jueves por la noche',
    'friday night': 'viernes por la noche', 'saturday night': 'sábado por la noche', 'sunday night': 'domingo por la noche',
    'january': 'enero', 'february': 'febrero', 'march': 'marzo', 'april': 'abril', 'june': 'junio', 'july': 'julio', 'august': 'agosto',
    'september': 'septiembre', 'october': 'octubre', 'november': 'noviembre', 'december': 'diciembre',
    'jan': 'ene', 'feb': 'feb', 'mar': 'mar', 'apr': 'abr', 'jun': 'jun', 'jul': 'jul', 'aug': 'ago', 'sep': 'sep', 'oct': 'oct', 'nov': 'nov', 'dec': 'dic',
    // --- briefing
    'good morning!': '¡Buenos días!', 'good afternoon!': '¡Buenas tardes!', 'good evening!': '¡Buenas noches!', "here's your weather for": 'Este es tu clima para',
    "right now it's": 'Ahora mismo hace', 'but it feels like': 'pero la sensación térmica es de', 'with gusts to': 'con ráfagas de',
    'it should stay dry for the next 18 hours.': 'Debería seguir seco las próximas 18 horas.', 'looking ahead:': 'Lo que viene:', 'looks warmest': 'parece el más cálido',
    'coldest': 'el más frío', 'snow is possible': 'es posible que nieve', 'the best chance of rain is': 'la mejor probabilidad de lluvia es el', 'no big rain chances': 'sin grandes probabilidades de lluvia',
    'bring': 'Lleva', 'a heavy coat, hat and gloves': 'un abrigo grueso, gorro y guantes', 'a warm jacket': 'una chaqueta abrigada', 'an umbrella': 'un paraguas',
    'extra time on the roads': 'tiempo extra en las carreteras', "that's your briefing from timberwolf wx.": 'Ese es tu resumen de Timberwolf Wx.',
    'is in effect': 'está en vigor', 'until': 'hasta', 'check storm mode for what to do right now.': 'Revisa el modo tormenta para saber qué hacer ahora.',
    'about normal': 'cerca de lo normal', 'warmer than normal': 'más cálido de lo normal', 'colder than normal': 'más frío de lo normal', 'than normal': 'de lo normal',
    "it'll be windy, with gusts up to": 'Hará viento, con ráfagas de hasta', 'is most likely': 'es más probable', 'from about': 'desde aproximadamente',
    'written automatically from the latest forecast': 'Escrito automáticamente con el pronóstico más reciente',
    // --- alerts & storms
    'tornado warning': 'Aviso de tornado', 'tornado watch': 'Vigilancia de tornado', 'severe thunderstorm warning': 'Aviso de tormenta eléctrica severa',
    'severe thunderstorm watch': 'Vigilancia de tormenta eléctrica severa', 'flash flood warning': 'Aviso de inundación repentina', 'flood watch': 'Vigilancia de inundación',
    'winter storm warning': 'Aviso de tormenta invernal', 'winter storm watch': 'Vigilancia de tormenta invernal', 'winter weather advisory': 'Advertencia de clima invernal',
    'blizzard warning': 'Aviso de ventisca', 'ice storm warning': 'Aviso de tormenta de hielo', 'wind chill advisory': 'Advertencia de sensación térmica', 'heat advisory': 'Advertencia de calor',
    'all quiet.': 'Todo tranquilo.', 'no storms expected': 'No se esperan tormentas', 'thunderstorms are possible, but they are not expected to be severe.': 'Es posible que haya tormentas, pero no se esperan severas.',
    'marginal': 'Marginal', 'slight': 'Ligero', 'enhanced': 'Aumentado', 'moderate': 'Moderado', 'within 25 miles of you': 'a menos de 25 millas de ti',
    // --- storm mode: what to do (full sentences, so the safety advice is complete in Spanish)
    'take cover now. a large, destructive tornado is confirmed. get to a basement or the most inside room of the lowest floor, cover your head, and stay there.': 'PROTÉGETE AHORA. Se confirmó un tornado grande y destructivo. Ve a un sótano o al cuarto más interior del piso más bajo, cúbrete la cabeza y quédate ahí.',
    'go now to a basement, or a small inside room on the lowest floor (closet, bathroom, hallway) away from windows. cover your head and neck. mobile homes and cars are not safe: get to a sturdy building.': 'Ve ahora a un sótano o a un cuarto pequeño interior del piso más bajo (clóset, baño, pasillo), lejos de las ventanas. Cúbrete la cabeza y el cuello. Las casas móviles y los autos no son seguros: ve a un edificio resistente.',
    'winds of 115 mph or more are coming. shelter as you would for a tornado: an inside room on the lowest floor, away from windows.': 'Se acercan vientos de 115 mph o más. Refúgiate como lo harías por un tornado: un cuarto interior del piso más bajo, lejos de las ventanas.',
    'life-threatening flooding. get to higher ground now. do not try to drive or walk through water.': 'Inundación que pone en peligro la vida. Sube a un terreno más alto ahora. No intentes manejar ni caminar por el agua.',
    'get indoors and stay away from windows. bring pets in, and move cars into a garage if you can do it safely before the storm arrives.': 'Entra a un lugar cerrado y aléjate de las ventanas. Mete a tus mascotas y, si puedes hacerlo con seguridad antes de que llegue la tormenta, guarda los autos en un garaje.',
    'move away from creeks, low spots and underpasses. never drive through a flooded road: 6 inches of moving water can knock you down and 12 inches can float a car.': 'Aléjate de arroyos, zonas bajas y pasos a desnivel. Nunca manejes por un camino inundado: 6 pulgadas de agua en movimiento pueden derribarte y 12 pulgadas pueden hacer flotar un auto.',
    'avoid travel: blowing snow can drop visibility to near zero. if you must go, carry a charged phone, blankets, water and a snack.': 'Evita viajar: la nieve con viento puede bajar la visibilidad casi a cero. Si tienes que salir, lleva un teléfono cargado, cobijas, agua y algo de comer.',
    'roads, sidewalks and power lines will ice up. stay off the roads if you can, charge your devices, and be ready for power outages.': 'Las calles, banquetas y cables eléctricos se cubrirán de hielo. Evita manejar si puedes, carga tus dispositivos y prepárate para apagones.',
    'heavy snow or ice is coming. plan to stay put or leave extra time, keep a winter kit in the car, and check on neighbors who may need help.': 'Viene nieve fuerte o hielo. Planea quedarte en casa o salir con tiempo extra, ten un kit de invierno en el auto y revisa a los vecinos que puedan necesitar ayuda.',
    'tornadoes are possible. know where you would shelter, keep your phone charged with alerts on, and keep shoes and a flashlight handy.': 'Es posible que haya tornados. Ten claro dónde te refugiarías, mantén tu teléfono cargado con las alertas activadas y ten a la mano zapatos y una linterna.',
    'severe storms are possible. keep an eye on the sky and this page, and be ready to head indoors quickly.': 'Es posible que haya tormentas severas. Vigila el cielo y esta página, y prepárate para entrar rápidamente.',
    'heavy rain could cause flooding. know a route that avoids low water crossings.': 'La lluvia fuerte podría causar inundaciones. Conoce una ruta que evite los cruces de agua bajos.',
    'a winter storm is possible. get groceries and medicine early and make a plan in case travel gets difficult.': 'Es posible una tormenta invernal. Compra comida y medicinas con anticipación y haz un plan por si se complica viajar.',
    'storm arrival': 'Llegada de la tormenta', 'around': 'alrededor de las', "from the storm's track; times are estimates": 'según la trayectoria de la tormenta; los horarios son estimados',
    'radar shows': 'El radar muestra', 'rotation': 'rotación', '(a tornado may be forming or on the ground)': '(puede estar formándose un tornado o ya estar en tierra)',
    'tornado confirmed': 'Tornado confirmado', '(seen by spotters or on radar)': '(visto por observadores o en el radar)', 'a tornado is': 'Es', 'possible': 'posible', 'with this storm': 'un tornado con esta tormenta',
    'hail up to': 'Granizo de hasta', 'wind gusts to': 'Ráfagas de viento de', 'damage threat': 'Amenaza de daños', 'moving': 'Se mueve hacia el', 'storm is nearly stationary': 'La tormenta está casi detenida',
    'full nws message': 'Mensaje completo del NWS', 'headed this way': 'Se dirige hacia aquí', 'storm headed this way': 'TORMENTA EN CAMINO',
    'no tornado, severe thunderstorm or flash flood warnings within 100 miles.': 'No hay avisos de tornado, tormenta severa ni inundación repentina a menos de 100 millas.',
    'penny-size': 'tamaño moneda de 1 centavo', 'nickel-size': 'tamaño moneda de 5 centavos', 'quarter-size': 'tamaño moneda de 25 centavos', 'half dollar-size': 'tamaño moneda de 50 centavos',
    'ping pong ball-size': 'tamaño pelota de ping-pong', 'golf ball-size': 'tamaño pelota de golf', 'hen egg-size': 'tamaño huevo', 'tennis ball-size': 'tamaño pelota de tenis',
    'baseball-size': 'tamaño pelota de béisbol', 'teacup-size': 'tamaño taza', 'softball-size': 'tamaño pelota de softbol',
    // --- wear / garden / misc
    'a heavy coat, hat and gloves': 'un abrigo grueso, gorro y guantes', 'a warm coat': 'un abrigo', 'a jacket or warm sweater': 'una chaqueta o suéter abrigado',
    'long sleeves and a light jacket or hoodie': 'manga larga y una chaqueta ligera o sudadera', 't-shirt or light long sleeves': 'camiseta o manga larga ligera',
    'umbrella or rain jacket': 'paraguas o impermeable', 'waterproof boots': 'botas impermeables', 'sunscreen': 'protector solar', 'sunglasses': 'lentes de sol',
    'dog walks': 'Paseos con el perro', 'growing season.': 'Temporada de crecimiento.', 'plants and lawns are dormant': 'Las plantas y el césped están en reposo',
    'mowing': 'Cortar el césped', 'fertilizing': 'Fertilizar', 'weed spray': 'Herbicida', 'best days for…': 'Mejores días para…',
    'school': 'Escuela', 'work': 'Trabajo', 'minimal': 'Mínimo', 'extreme': 'Extremo', 'loading…': 'Cargando…',
  };
  const keys = Object.keys(P).sort((a, b) => b.length - a.length);
  const esc = s => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const RE = new RegExp(`(?<![\\p{L}\\p{N}'])(${keys.map(esc).join('|')})(?![\\p{L}\\p{N}])`, 'giu');
  const cap = (src, out) => src[0] && src[0] === src[0].toUpperCase() && src[0] !== src[0].toLowerCase() ? out[0].toUpperCase() + out.slice(1) : out;
  const RULES = [[/(\d+)\s*(min|h|hours?|days?|months?|years?) ago/gi, (m, n, u) => `hace ${n} ${{min: 'min', h: 'h', hour: 'hora', hours: 'horas', day: 'día', days: 'días', month: 'mes', months: 'meses', year: 'año', years: 'años'}[u.toLowerCase()] || u}`],
    [/\b(Mon|Tue|Wed|Thu|Fri|Sat|Sun),/g, (m, d) => ({Mon: 'lun', Tue: 'mar', Wed: 'mié', Thu: 'jue', Fri: 'vie', Sat: 'sáb', Sun: 'dom'}[d] + ',')], [/\bMay (\d)/g, 'mayo $1'], [/\bin (?=\p{Lu})/gu, 'en '],
    [/\b(enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|noviembre|diciembre) (\d{1,2})\b/gi, (m, mo, d) => `${d} de ${mo.toLowerCase()}`],
    [/\b(ene|feb|abr|jun|jul|ago|sep|oct|nov|dic) (\d{1,2})\b/gi, (m, mo, d) => `${d} ${mo.toLowerCase()}`],
    [/\b([Aa]n?) (aviso|vigilancia|advertencia)\b/g, (m, a, w) => `${a[0] === 'A' ? 'U' : 'u'}${w === 'aviso' ? 'n' : 'na'} ${w}`], [/\b(\d{1,2}):(\d\d) ?AM\b/g, '$1:$2 a. m.'], [/\b(\d{1,2}):(\d\d) ?PM\b/g, '$1:$2 p. m.'], [/\b(\d{1,2}) ?AM\b/g, '$1 a. m.'], [/\b(\d{1,2}) ?PM\b/g, '$1 p. m.']];
  RULES.push([/\(in (\d+)/g, '(en $1']);
  RULES.push([/\bfor (?=\p{Lu})/gu, 'para '], [/\(([\d hrmin]+?) left\)/g, '(quedan $1)']);
  RULES.push([/([ap])\. m\.\./g, '$1. m.']);   // no double period after a. m. / p. m. at the end of a sentence
  // capital letter only at the start of a text or sentence (Spanish doesn't capitalize days, months or forecast words mid-sentence)
  const T = s => { if (!s || !/[A-Za-z]/.test(s)) return s;
    let o = s.replace(RE, (m, _g, at, str) => { const out = P[m.toLowerCase()] || m, before = str.slice(0, at);
      return /(^|[.!?:·(]\s*|^\W*)$/.test(before) ? cap(m, out) : out.charAt(0).toLowerCase() + out.slice(1); });
    RULES.forEach(([r, f]) => { o = o.replace(r, f); }); return o; };
  const done = new WeakMap(), SKIP = new Set(['SCRIPT', 'STYLE', 'TEXTAREA', 'CODE', 'PRE', 'NOSCRIPT']);
  const walk = root => {
    if (root.nodeType === 3) { const p = root.parentNode; if (!p || SKIP.has(p.nodeName) || (p.closest && p.closest('[data-noes]'))) return;
      if (done.get(root) === root.nodeValue) return; const t = T(root.nodeValue); if (t !== root.nodeValue) root.nodeValue = t; done.set(root, root.nodeValue); return; }
    if (root.nodeType !== 1 || SKIP.has(root.nodeName) || root.hasAttribute('data-noes')) return;
    for (const a of ['title', 'placeholder', 'aria-label']) if (root.hasAttribute(a)) { const v = root.getAttribute(a), t = T(v); if (t !== v) root.setAttribute(a, t); }
    if (root.nodeName === 'OPTION') { const t = T(root.textContent); if (t !== root.textContent) root.textContent = t; return; }
    root.childNodes.forEach(walk);
  };
  let queued = new Set(), raf = 0;
  const flush = () => { raf = 0; const q = queued; queued = new Set(); q.forEach(n => { if (n.isConnected) walk(n); }); };
  const start = () => { walk(document.body);
    new MutationObserver(ms => { ms.forEach(m => { if (m.type === 'characterData') queued.add(m.target); else m.addedNodes.forEach(n => queued.add(n)); }); if (!raf) raf = requestAnimationFrame(flush); })
      .observe(document.body, {childList: true, subtree: true, characterData: true}); };
  return {T, start};
})();
