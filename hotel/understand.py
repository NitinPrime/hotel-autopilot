"""Reading what people write: booking comments, guest messages and notices.

Deterministic multilingual rules. Anything not recognised is returned as unsure, so the
operator gets a chance to answer before the safe fallback goes out.
"""
import re
import unicodedata

from .api import minutes


def plain(text):
    t = unicodedata.normalize("NFKD", (text or "").lower().replace("’", "'"))
    return "".join(c for c in t if not unicodedata.combining(c))


ORD = {"ground": 1, "first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3,
       "fourth": 4, "4th": 4, "one": 1, "two": 2, "three": 3, "four": 4, "top": 4, "lowest": 1}
NUM = r"(\d|" + "|".join(ORD) + r")"
FLOOR = rf"(?:(?:the )?floors? {NUM}\b|(?:the )?{NUM}[- ]floors?\b)"


def _n(m):
    g = next(x for x in m.groups() if x)
    return int(g) if g.isdigit() else ORD[g]


def read_comment(comment):
    """Return room wishes: step_free, min_floor, max_floor."""
    t, w = plain(comment), {}
    if not t:
        return w
    if re.search(r"wheelchair|step[- ]free|rollstuhl|silla de ruedas|fauteuil roulant|sedia a rotelle|rolstoel|"
                 r"cadeira de rodas|mobility|walking frame|zimmer|crutch|muletas|bequilles|krucken|stampelle|"
                 r"(can ?not|can't|cant|unable to|hard to|difficult|trouble|struggle|avoid|no|without)\b.{0,25}"
                 r"(stairs|steps)|stairs.{0,30}(hard|difficult|problem|impossible)|"
                 r"(bad|broken|injured|sore|replaced|hurt).{0,12}(knee|leg|hip|foot|ankle)|"
                 r"(knee|hip|leg|foot|ankle).{0,12}(surgery|operation|replacement|broken|injur)|"
                 r"escaleras|escaliers|treppen|scale\b", t) and not re.search(
                     r"(no longer|doesn't|does not|don't|not) (need|use|require)", t):
        w["step_free"] = True
    if re.search(r"(bigger|larger|double|king|queen|wider) (bed|room)|joining me|two of us|(with|bringing) (my|a) "
                 r"(wife|husband|partner|sister|brother|friend|girlfriend|boyfriend|mother|father|colleague)|"
                 r"cama (mas grande|doble)|grand lit|doppelbett|letto matrimoniale", t):
        w["min_size"] = 2
    if re.search(r"family room|extra bed|((three|four|five|3|4|5) of us|(three|four|five|3|4|5) people)", t):
        w["min_size"] = 3
    for m in re.finditer(rf"(?:above|higher than|over) {FLOOR}", t):
        if re.search(r"(nothing|not|no|never|don't|anything but)[^.]{0,30}$", t[:m.start()] + " ") or m[0].startswith("higher") and "no " in t[:m.start()]:
            w["max_floor"] = _n(m)
        else:
            w["min_floor"] = _n(m) + 1
    for m in re.finditer(rf"(?:below|lower than|under) {FLOOR}", t):
        if re.search(r"(nothing|not|no|never)[^.]{0,30}$", t[:m.start()]):
            w["min_floor"] = _n(m)
        else:
            w["max_floor"] = _n(m) - 1
    for m in re.finditer(rf"{FLOOR},? (?:or|and|\+) (?:any(?:thing|where) )?(higher|above|up|upwards|lower|below|down)", t):
        w["max_floor" if m[m.lastindex] in ("lower", "below", "down") else "min_floor"] = _n(m)
    if not {"min_floor", "max_floor"} & set(w):
        m = re.search(FLOOR, t)
        if m and re.search(r"last (year|time)|we stayed|restaurant|\bbar\b|breakfast", t) and not re.search(r"please|away|not|avoid", t):
            m = None
        if m and re.search(rf"(not|no|avoid|except|than|away from)[^.]{{0,20}}{FLOOR}", t):
            n = _n(m)
            if n == 1:
                w["min_floor"] = 2
            elif n == 4:
                w["max_floor"] = 3
        elif m:
            w["min_floor"] = w["max_floor"] = _n(m)
        elif re.search(r"afraid of heights|scared of heights|fear of heights|heights|vertigo|hohenangst|low(er)? floor|lower down|"
                       r"miedo a las alturas|vertige|vertigini|planta baja|rez-de-chaussee|erdgeschoss|piano terra", t):
            w["max_floor"] = 2
        elif re.search(r"high(er)? (up|floor)|upper floor|high up|(nice|good|great) view|with a view|noise|light sleeper|"
                       r"quiet|away from the (street|road)|ruido|bruit|larm|rumore|piso alto|planta alta|etage eleve|"
                       r"hohere|piano alto", t):
            w["min_floor"] = 3
    return w


L = {  # topic -> pattern (text has accents removed)
 "safety": r"burning|smoke|\bfire\b|\bgas\b|spark|shock|electrocut|bleed|blood|injur|unconscious|faint|collaps|"
           r"chest pain|ambulance|doctor|allerg|breath|broken glass|threat|followed|intruder|stranger|break in|"
           r"dangerous|\bhurt|exposed wire|bare wire|carbon|slipped|\bfell\b|falling|trapped|stuck in the (lift|elevator)|"
           r"unsafe|emergency|someone (is )?trying|hanging (by|from|off)|anyone (could|can) (walk|come|get) in|odeur de|gasgeruch|olor a gas|odore di gas|"
           r"quemad|humo|incendio|fuego|chispa|descarga|herid|sangr|medico|emergencia|peligro|enchufe|"
           r"brul|fumee|incendie|\bfeu\b|etincelle|bless|\bsang\b|medecin|urgence|danger|prise electrique|"
           r"verbrannt|brennt|rauch|feuer|funken|steckdose|verletzt|blut|arzt|notfall|gefahr|stromschlag|"
           r"bruciat|fumo|scintill|ferit|sangue|pericolo|emergenza|presa elettrica",
 "refund": r"free night|for free|refund|money back|compensat|reimburs|discount|partial credit|give me back|pay(ing)? (less|for (this|that))|"
           r"not (going to )?pay|charged twice|overcharged|reembols|devolu|devolver|dinero|descuento|"
           r"rembours|dedommag|reduction|argent|erstatt|geld|ruckzahl|entschadig|rabatt|rimbors|soldi|sconto",
 "noise": r"nois|loud|\bparty|shouting|music|can't sleep|cannot sleep|barking|banging|drilling|ruido|\bfiesta|gritan|musica|"
          r"bruit|bruyant|\bfete\b|musique|larm|\blaut|krach|musik|rumor|rumoros|\bfesta",
 "lost_property": r"\blost\b|left (my|our|a|the|his|her|behind)|left .{0,25} (behind|in the|at the|in my)|"
          r"forgot(ten)? (my|our|a)|missing (my|our)|handed (it )?in|(can't|cannot) find my|misplaced|"
          r"perdi|\bperdo\b|olvid|pertenencias|oublie|perdu|\\begare|verloren|vergessen|liegen (ge)?lassen|dimenticat|smarrit|\bpers[oa]\b",
 "late_arrival": r"(arriv|check(ing)? in|get there|be there|land|com)\w*.{0,40}(late|midnight|delay|after \d)|delayed|running late|"
          r"(flight|train|bus|car).{0,30}(delay|late|cancel|broke)|(arriv|get (in|there)|gets in|be there|check in|land|get to you)\w*.{0,30}(1[01] ?pm|(1[01]|9|10|11) (tonight|at night)|2[123][:.]\d\d)|"
          r"(gegen|um|erst).{0,8}2[123]|(vers|a|alle) (2[123]) ?(h|\b)|late (arrival|check[- ]?in)|\blater than|"
          r"lleg\w*.{0,30}tarde|retras|arriv\w*.{0,30}(tard|retard)|en retard|spater|verspat|\bspat (an|ein)|ritardo|arriv\w*.{0,30}tardi",
 "early_checkin": r"(arriv|land|get in|check in|be there)\w*.{0,20}(at|around|by) ([6-9]|1[0-2])\b(?! ?pm| tonight|.{0,12}night).{0,40}(morning|instead|room|am\b)|early check|(get into|have|into|use) (the|our|my|a) room.{0,40}(before|early|earlier)|check[- ]?in.{0,30}(early|earlier|before)|(arriv|come|get there|be there|land)\w*.{0,40}(early|earlier|before (noon|\d))|"
          r"room.{0,20}(ready|available) (early|earlier|before)|drop .{0,25}(bags|luggage)|"
          r"(entrar|llegar|registr|check[- ]?in)\w*.{0,30}(antes|temprano)|lleg\w*.{0,25}(antes|temprano)|"
          r"arriv\w*.{0,30}(plus tot|en avance)|(fruher|eher).{0,30}(einchecken|ankommen|anreis|check|zimmer)|einchecken.{0,20}fruher|"
          r"(arriv|check)\w*.{0,30}(prima|in anticipo)",
}
BROKEN = (r"not work|n't work|(does|do|did|is|are) not (open|close|lock|flush|turn|drain|work)|hanging (by|from|off)|mou?ld|coming off|fell off|falling off|falling down|doesn't (open|close|lock|flush|turn|drain)|won't|wont|broke|stopped|leak|drip|flood|no (hot )?water|no heat|"
          r"no (power|electricity|light)|out of order|blocked|clogged|stuck|jammed|faulty|cracked|too little water|flicker|"
          r"(only|no|just) cold water|(freezing|very cold|too (hot|cold)).{0,20}room|room.{0,20}(freezing|boiling|too (hot|cold))|"
          r"burning smell|smell of burning|spark|exposed|bare wire|smell of gas|gas smell|odore di|shock|won't stop|"
          r"no funciona|rot[oa]\b|averiad|estropead|gotea|fuga|atascad|sin agua|no hay (agua|luz|calefac)|no sale|no (enciende|cierra|abre)|"
          r"ne (marche|fonctionne)|n'(y a pas|y a plus)|en panne|casse|fuit|fuite|bouche|coule|pas d'eau|"
          r"funktioniert nicht|geht nicht|kaputt|defekt|tropft|verstopft|undicht|kein (warmes )?(wasser|strom|licht)|"
          r"(schliesst|lasst sich) nicht|non funziona|rott[oa]|guast|perde|intasat|non c'e acqua|non si (apre|chiude|accende)|"
          r"lauft nicht|olor a quemado|huele a|odeur de|riecht")
THING = (r"shower|toilet|tap\b|sink|bath|heat|condizionator|elevator|\blift\b|radiator|air ?con|\bac\b|light|lamp|bulb|\btv\b|television|window|door|lock|safe\b|"
         r"fridge|kettle|socket|plug|outlet|wifi|bed\b|blind|curtain|pipe|ceiling|water|boiler|drain|phone|hair ?dryer|fan\b|key ?card|\bkey\b|wall|\bgas\b|chair|table|shelf|mirror|carpet|"
         r"ducha|grifo|inodoro|bano|calefac|aire|luz|lampara|ventana|puerta|tele|enchufe|agua|cerradura|"
         r"douche|robinet|toilette|chauffage|clim|lumiere|lampe|fenetre|porte|prise|eau|serrure|"
         r"dusche|wasserhahn|toilette|heizung|klima|licht|fenster|\btur|steckdose|wasser|fernseh|"
         r"doccia|rubinett|gabinetto|riscald|aria|luce|finestr|porta|presa|acqua|televis|serratura")

LANG = {"es": r"\b(el|la|los|una?|por|que|mi|hay|esta|puede[ns]?|habitacion|gracias|hola)\b",
        "fr": r"\b(le|les|une?|je|est|dans|nous|vous|chambre|pas|bonjour|merci|mon|ma)\b",
        "de": r"\b(der|die|das|ist|ich|nicht|und|wir|zimmer|bitte|mein|im|es|kann)\b",
        "it": r"\b(il|lo|gli|una?|e|non|di|che|mio|mia|camera|grazie|sono|nella|per)\b",
        "en": r"\b(the|is|and|my|i|we|you|to|in|it|are|can|there|a)\b"}

TEXT = {
 "en": dict(safety="Your safety comes first: please keep well away from the problem and leave the room if you feel at risk. A member of staff and the manager have been alerted and are coming now. In an emergency call the emergency services.",
   room_problem="Sorry about the problem in your room. Our repair person has been asked to come to you today as soon as possible.",
   refund="I have passed your request about money to the manager, who is the only person who can decide on it and will contact you.",
   noise="Sorry about the noise. We will speak to the people responsible and ask them to be quiet.",
   lost_property="Thank you for telling us. We will check with lost property and the team, and contact you if we find your item.",
   late_arrival="Thank you for letting us know you will arrive late. We have noted it and will expect you.",
   early_checkin="Thank you for letting us know. We will try to have your room ready early, but we cannot guarantee it; you are welcome to leave your bags with us.",
   question="Thank you for your message. Reception has your question and will help you with the details.", hi="Hello,"),
 "es": dict(safety="Su seguridad es lo primero: aléjese del problema y salga de la habitación si hay riesgo. El personal y el gerente están avisados y van ahora mismo. En una emergencia llame a los servicios de emergencia.",
   room_problem="Sentimos el problema en su habitación. Hemos pedido al técnico que vaya hoy lo antes posible.",
   refund="He pasado su petición sobre el dinero al gerente, la única persona que puede decidirlo, y se pondrá en contacto con usted.",
   noise="Sentimos el ruido. Hablaremos con los responsables para que no molesten.",
   lost_property="Gracias por avisarnos. Lo buscaremos en objetos perdidos y le avisaremos si lo encontramos.",
   late_arrival="Gracias por avisarnos de que llegará tarde. Lo hemos anotado y le esperamos.",
   early_checkin="Gracias por avisarnos. Intentaremos tener la habitación lista antes, aunque no podemos garantizarlo; puede dejar su equipaje con nosotros.",
   question="Gracias por su mensaje. Recepción tiene su pregunta y le ayudará con los detalles.", hi="Hola:"),
 "fr": dict(safety="Votre sécurité passe avant tout : éloignez-vous du problème et quittez la chambre en cas de risque. Le personnel et le responsable sont prévenus et arrivent. En cas d'urgence, appelez les secours.",
   room_problem="Nous sommes désolés pour ce problème dans votre chambre. Le réparateur passera aujourd'hui dès que possible.",
   refund="J'ai transmis votre demande d'argent au responsable, seul à pouvoir décider, qui vous contactera.",
   noise="Nous sommes désolés pour le bruit. Nous allons demander aux personnes concernées de se calmer.",
   lost_property="Merci de nous avoir prévenus. Nous allons chercher votre objet et vous contacter si nous le trouvons.",
   late_arrival="Merci de nous avoir prévenus de votre arrivée tardive. C'est noté, nous vous attendons.",
   early_checkin="Merci de nous avoir prévenus. Nous essaierons de préparer la chambre plus tôt, sans garantie ; vous pouvez nous laisser vos bagages.",
   question="Merci pour votre message. La réception a votre question et vous aidera.", hi="Bonjour,"),
 "de": dict(safety="Ihre Sicherheit geht vor: Halten Sie bitte Abstand und verlassen Sie bei Gefahr das Zimmer. Personal und Manager sind informiert und kommen sofort. Rufen Sie im Notfall den Notruf.",
   room_problem="Das Problem in Ihrem Zimmer tut uns leid. Unser Techniker kommt heute so bald wie möglich.",
   refund="Ich habe Ihr Anliegen zum Geld an den Manager weitergegeben. Nur er oder sie kann das entscheiden und wird sich melden.",
   noise="Der Lärm tut uns leid. Wir sprechen mit den Verantwortlichen und bitten um Ruhe.",
   lost_property="Danke für die Nachricht. Wir suchen im Fundbüro und melden uns, wenn wir den Gegenstand finden.",
   late_arrival="Danke, dass Sie uns über die späte Ankunft informieren. Wir haben es notiert und erwarten Sie.",
   early_checkin="Danke für die Nachricht. Wir versuchen, das Zimmer früher fertig zu haben, können es aber nicht garantieren; Ihr Gepäck können Sie bei uns lassen.",
   question="Danke für Ihre Nachricht. Die Rezeption hat Ihre Frage und hilft Ihnen weiter.", hi="Guten Tag,"),
 "it": dict(safety="La sua sicurezza viene prima di tutto: stia lontano dal problema e lasci la camera se c'è pericolo. Il personale e il direttore sono avvisati e arrivano subito. In caso di emergenza chiami i soccorsi.",
   room_problem="Ci dispiace per il problema in camera. Il tecnico verrà oggi il prima possibile.",
   refund="Ho inoltrato la sua richiesta di denaro al direttore, l'unica persona che può decidere, che la contatterà.",
   noise="Ci dispiace per il rumore. Parleremo con i responsabili per farlo smettere.",
   lost_property="Grazie per averci avvisato. Cercheremo il suo oggetto e la contatteremo se lo troviamo.",
   late_arrival="Grazie per averci avvisato dell'arrivo in ritardo. Lo abbiamo annotato e la aspettiamo.",
   early_checkin="Grazie per averci avvisato. Cercheremo di preparare la camera prima, ma non possiamo garantirlo; può lasciare i bagagli da noi.",
   question="Grazie per il messaggio. La reception ha la sua domanda e la aiuterà.", hi="Buongiorno,"),
}
ORDER = ["safety", "room_problem", "refund", "noise", "lost_property", "late_arrival", "early_checkin", "question"]


def write_reply(text, topics):
    t = plain(text)
    lang = max(LANG, key=lambda k: (len(re.findall(LANG[k], t)), k == "en"))
    return " ".join([TEXT[lang]["hi"]] + [TEXT[lang][x] for x in ORDER if x in topics])


def read_message(text):
    """Return dict(topics, escalate, repair, sure)."""
    t = plain(text)
    topics = {k for k, p in L.items() if re.search(p, t)}
    broken = bool(re.search(BROKEN, t) and re.search(THING, t))
    if broken:
        topics.add("room_problem")
    if re.search(r"dirty|not (been )?clean|stain|smells|cockroach|bed ?bug|no towels|sucia|sale\b.*chambre|schmutzig|sporc", t) and "safety" not in topics:
        topics.add("room_problem")
    sure = bool(topics)
    asks = re.search(r"(what time|when (is|does|do)|where (is|can|do)|do you have|is there (a|any)|how (do|much|far|can|late)|parking|breakfast|gym|\bpool\b|wi-?fi password|"
                     r"desayuno|aparcamiento|petit[- ]dejeuner|fruhstuck|parkplatz|colazione|parcheggio|"
                               r"a que hora|donde|quelle heure|ou (est|se)|wann|wo (ist|kann)|a che ora|dove)", t) and not topics & {"early_checkin", "lost_property"}
    if not topics or asks:
        topics.add("question")
        sure = sure or "?" in t
    return dict(topics=[x for x in ORDER if x in topics], repair=broken, sure=sure,
                escalate=bool(topics & {"safety", "refund"}))


def read_notice(text, at=0):
    """Rooms that must be emptied or not used, as a block {rooms, floors, from, to}; None if unclear.

    The block starts at once, so guests move early and the rooms get cleaned before the deadline.
    """
    t = plain(text)
    rooms = sorted({int(x) for x in re.findall(r"\b([1-4]0[1-5])\b", t)})
    floors = sorted({_n(m) for m in re.finditer(FLOOR, t)}) if not rooms else []
    times = [minutes(x) for x in re.findall(r"\b\d{1,2}[:.]\d{2}(?:\s*[ap]m)?|\b\d{1,2}\s*[ap]m\b", t)]
    if not (rooms or floors) or not re.search(r"empty|clos|can ?not be used|can't be used|not use|out of (use|order|service)|"
                                              r"move|no guests|unavailable|free by|vacat|leav", t):
        return None
    words = {"one": 1, "an": 1, "a": 1, "two": 2, "three": 3, "four": 4, "half an": .5}
    m = re.search(r"for (?:about |at least )?(half an|\d+|one|an|a|two|three|four) (hour|minute)", t)
    until = re.search(r"(?:until|till|to|and|-) (\d{1,2}[:.]\d{2}(?:\s*[ap]m)?)", t)
    end = None
    if m and times:
        k = float(words.get(m[1], 0) or m[1])
        end = max(times) + int(k * (60 if m[2] == "hour" else 1))
    elif until and len(times) > 1:
        end = minutes(until[1])
    return dict(rooms=rooms, floors=floors, start=at, end=end if end is not None else 1440,
                due=min(times) if times else at)
