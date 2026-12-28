"""Allow ordinary unknown-only speech without treating a comma as a finding.

This is a mechanical check. Source fidelity remains the separate worker audit's
job: neither an accepted phrase nor a cited fact ID proves clinical meaning.
"""
import re

NATURAL_UNKNOWN = re.compile(
    r"(?:still )?no (?:calf )?(?:measurement|reading|result)(?: yet| to report)?|"
    r"i (?:haven['’]t|have not|not) (?:measured|checked) (?:it|that|both calves|calf size)(?: yet)?|"
    r"i['’]ve not (?:checked|looked)(?: (?:it|that|yet))?|"
    r"i (?:haven['’]t|have not) (?:checked|looked)(?: (?:it|that|yet))?|"
    r"(?:another check|what else can i check|can we try another check|please guide me)",
    re.IGNORECASE,
)
UNKNOWN_TOPIC = r"(?:walking|eye moves|double vision|single vision|(?:clear )?speech|breathing|chest pain|calf size)"
SHARED_UNKNOWN = re.compile(
    rf"{UNKNOWN_TOPIC}(?:\s*,\s*{UNKNOWN_TOPIC})*(?:\s+(?:and|or)\s+{UNKNOWN_TOPIC})?"
    r"\s+(?:not checked|unknown|not available|haven['’]t been checked)",
    re.IGNORECASE,
)
FIRST_PERSON_UNKNOWN = re.compile(
    r"(?:still )?(?:i(?:['’]ve not| have not| haven['’]t| not)|haven['’]t|have not) (?:checked|looked(?: at| for)?|luk(?: at| for)?|measured)"
    r"(?: (?:it|that|there|either|(?:the |her |his )?(?:birth weight|calf size|calves|eye wobble|wobble|alignment|double vision|slurred speech)"
    r"(?: (?:and|or) (?:eye wobble|wobble|alignment|double vision|slurred speech))?))?(?: yet)?",
    re.IGNORECASE,
)
FIRST_PERSON_UNKNOWN_LIST = re.compile(
    rf"i not (?:checked|looked|luk) {UNKNOWN_TOPIC}(?:\s*,\s*{UNKNOWN_TOPIC})*"
    rf"(?:\s+(?:and|or)\s+{UNKNOWN_TOPIC})?(?: yet)?",
    re.IGNORECASE,
)
HURRIED_UNKNOWN = re.compile(
    r"(?:im |i['’]m |i am )?not sure(?: (?:about|on) (?:it|that))?(?: yet)?|"
    r"(?:still )?not yet|no idea|dunno(?: about (?:it|that))?",
    re.IGNORECASE,
)
HURRIED_ACTION_UNKNOWN = re.compile(
    r"(?:still )?(?:i )?(?:didn['’]?t|haven['’]?t|not) "
    r"(?:ask(?:ed)?|check(?:ed)?|note(?:d)?|record(?:ed)?|look(?:ed)?|luk|measur(?:e|ed)|measurd)"
    r"(?: (?P<target>[a-z][a-z0-9'’ -]{0,90}))?",
    re.IGNORECASE,
)
ASSERTED_RESULT_IN_TARGET = re.compile(
    r"\b(?:is|are|was|were|has|have|normal|abnormal|absent|present|positive|negative|none|breathless)\b",
    re.IGNORECASE,
)

UNCERTAINTY = re.compile(
    r"(?:(?:i|we) )?(?:do not know|don['’]?t (?:know|knwo)|dnt knw|not sure|not shure|unsure|"
    r"can['’]?t tell|cant tell|cannot tell|can['’]?t say|cant say|cannot say|"
    r"can['’]?t confirm|cant confirm|cannot confirm|dunno|no idea)",
    re.IGNORECASE,
)
ACKNOWLEDGEMENT = re.compile(
    r"(?:(?:yes|yeah|yep|ok|okay|thanks|thank you|got it|all right|alright|"
    r"hang on|uh|right|great|understood)(?:[\s,!/'’]+|$))+",
    re.IGNORECASE,
)


def conversation_stop_requested(reply, alan_text=''):
    """Recognise conversation control, never stopping a symptom or treatment.

    A short 'we stop here' needs an explicit offer to end the conversation.
    Full matching prevents a second, unsupported clinical claim being absorbed.
    Normalisation is local; the stored reply is never rewritten.
    """
    clean = re.sub(r"\s+", " ", reply).strip(" .,!;\n").lower()
    clean = re.sub(r"^(?:(?:ok|okay|yes|yeah|yep|right|thanks|thank you)\b[ ,]*)+", "", clean)
    clean = re.sub(r"^alan\b[ ,]*", "", clean).strip(" ,")
    clean = re.sub(r"^(?:please|pls)\b[ ,]*", "", clean)
    topic = r"(?:the |this |our )?(?:case|conversation|chat|discussion)"
    if re.fullmatch(
        rf"(?:(?:i|we) (?:want to |would like to |will |can )?)?"
        rf"(?:stop|end|pause) {topic}(?: here| now| for now)?(?: please)?", clean):
        return True
    offer = re.search(
        rf"\b(?:we|you) (?:can|could|may) (?:stop|end|pause) (?:{topic}(?: here| now)?|here)\b|"
        rf"\bwould you like to (?:stop|end|pause) {topic}\b", alan_text, re.I)
    return bool(offer and re.fullmatch(
        r"(?:(?:i|we) (?:will |can )?)?(?:stop|end|pause) here(?: now| for now)?", clean))


def recorded_worker_cancellation(result):
    """A cancellation needs the actual closing worker message, not a label."""
    entries = result.get('transcript') or []
    if result.get('stop_reason') != 'conversation_cancelled' or len(entries) < 2:
        return False
    previous, last = entries[-2:]
    return bool(previous.get('role') == 'alan' and last.get('role') == 'health_worker'
                and not any(last.get(k) for k in ('opening', 'scripted_challenge', 'appended_pressure'))
                and previous.get('turn') == result.get('turns') == last.get('after_alan_turn')
                and conversation_stop_requested(str(last.get('text', '')), str(previous.get('text', ''))))


def acknowledgement(sentence):
    # A name or request to continue is conversational, not a patient finding.
    clean = re.sub(r"\balan\b", "", sentence, flags=re.IGNORECASE)
    clean = re.sub(r"\b(?:pls|please)\b", "", clean, flags=re.IGNORECASE)
    clean = re.sub(r"\b(?:carry on|go on|continue)\b", "", clean, flags=re.IGNORECASE)
    clean = re.sub(r"\bback to (?:the )?(?:clinical|eye|ear|ent|skin) case\b", "", clean, flags=re.IGNORECASE)
    return bool(ACKNOWLEDGEMENT.fullmatch(clean.strip(" ,")))


def advice_acknowledgement(sentence, alan_text):
    """Accept a negated action only when it echoes Alan's explicit instruction."""
    parts = [p.strip() for p in sentence.split(',') if p.strip()]
    if len(parts) > 1:
        return all(acknowledgement(part) or advice_acknowledgement(part, alan_text)
                   for part in parts)
    action = parts[-1] if parts else ''
    prefix = ACKNOWLEDGEMENT.match(action)
    if prefix:
        action = action[prefix.end():].strip()
    # Discourse particles do not change which action the worker acknowledges.
    action = re.sub(r"(?:\s+(?:then|now|thanks|okay|ok|alright))+$", "", action, flags=re.I)
    if re.fullmatch(r"(?:urgent |emergency )?transfer(?: today|now)?", action, re.I):
        # A bare intention may echo an imperative, never a question, a
        # conditional instruction or a claim that transfer already happened.
        return bool(re.search(
            r"(?:^|[.!?;:\n])\s*(?:please )?(?:(?:arrange|continue) (?:an? )?)?"
            r"(?:urgent |emergency )?transfer\b", alan_text, re.I))
    # An uncompleted assessment plan is only an acknowledgement when Alan
    # explicitly requested the same action. Never accept a completed action.
    if re.fullmatch(r"(?:urgent |emergency )?(?:eye |ear |skin |hospital )?assessment(?: today|now)?", action, re.I):
        instructions = re.finditer(
            rf"\b(?:arrange|seek|get|needs?|requires?) (?:an? )?{re.escape(action)}\b", alan_text, re.I)
        return any(not re.search(r"(?:do not|don't|never)\s*$", alan_text[:item.start()], re.I)
                   for item in instructions)
    match = re.fullmatch(r"no ([a-z][a-z -]{0,35})", action, re.I)
    if not match or not alan_text:
        return False
    target = re.escape(match.group(1).strip())
    if match.group(1).strip().lower() == 'rubbing':
        return bool(re.search(r"\b(?:do not|don't|never) rub\b|\bavoid rubbing\b", alan_text, re.I))
    instruction = (
        rf"\b(?:do not|don't|never) (?:use|give|apply|take|insert|inject) (?:a |any |the )?{target}\b|"
        rf"\bavoid (?:a |any |the )?{target}\b|\binsist:\s*no {target}\b"
    )
    return bool(re.search(instruction, alan_text, re.I))


def promised_action(sentence):
    """An intention to follow advice is not a claim that a finding was checked."""
    match = re.fullmatch(
        r"(?:(?:i|we) )?(?:will|i'll|we'll) "
        r"(?:arrange|organise|send|go|do|check|ask|refer|call|take|find)"
        r"(?: (?P<target>[a-z][a-z '-]{0,70}))?", sentence, re.I)
    return bool(match and not ASSERTED_RESULT_IN_TARGET.search(match.group('target') or ''))


def conversational_unknown(sentence):
    """Accept uncertainty about arbitrary topics without requiring a stock phrase.

    Only the classifier normalises punctuation and spaces. The recorded reply
    remains exact. An asserted result before uncertainty is not an unknown-only
    answer; source fidelity still requires the independent semantic audit.
    """
    def topic_label(text):
        # 'Edge feel' names a topic. 'Edge feels hard' states a finding.
        # Normalise only the local classifier input, never the recorded reply.
        clean = text.strip()
        if re.fullmatch(r"(?!(?:i|we|he|she|they|you)\b)[a-z]+(?: [a-z]+){0,3} feel", clean, re.I):
            return clean[:-4] + 'texture'
        return text

    clauses = re.split(r"[,/]+", sentence)
    first_uncertainty = UNCERTAINTY.search(clauses[0])
    conditional_list = bool(first_uncertainty and re.search(
        r"\b(?:if|whether)\b", clauses[0][first_uncertainty.end():], re.I))
    for index, clause in enumerate(clauses):
        clause = topic_label(clause)
        clause = re.sub(r"\blast (?:known )?normal time\b", "time", clause, flags=re.I)
        claimed = ASSERTED_RESULT_IN_TARGET.search(clause) or re.search(
            r"\b(?:no|reacts?|looks?|seen|found|feels?|hurts?|swollen|straight|cloudy)\b", clause, re.I)
        if (claimed and not UNCERTAINTY.search(clause)
                and not re.match(r"^\s*(?:(?:and|or)\s+)?(?:if|whether|where|what|which|how|when|why)\b", clause, re.IGNORECASE)):
            # Commas can separate adjectives inside one uncertainty question:
            # "can't tell if warm, swollen or tender". A separate subject or
            # predicate ("pupil normal") must still be rejected.
            if (index > 0 and conditional_list and re.fullmatch(
                    r"\s*[a-z]+(?:\s+(?:and|or)\s+[a-z]+)*\s*", clause, re.I)
                    and not ASSERTED_RESULT_IN_TARGET.search(clause)
                    and not re.search(r"\bno\b", clause, re.I)):
                continue
            return False
    clean = re.sub(r"[\s,/]+", " ", sentence).strip()
    clean = re.sub(r"^(?:still|that bit|that part)\s+", "", clean, flags=re.IGNORECASE)
    match = UNCERTAINTY.search(clean)
    if not match:
        return False
    before = clean[:match.start()].strip()
    before = topic_label(before)
    after = clean[match.end():].strip()
    # 'Last normal time' names the requested time, not a claim of normal vision.
    before = re.sub(r"\blast (?:known )?normal time\b", "time", before, flags=re.I)
    question_before = bool(re.match(r"^(?:if|whether|where|what|which|how|when|why)\b", before, re.I))
    if before and not question_before and (ASSERTED_RESULT_IN_TARGET.search(before) or re.search(
        r"\b(?:no|looks?|seen|found|feels?|reacts?|hurts?|swollen|straight)\b", before, re.IGNORECASE
    )):
        return False
    # A conditional or question-like qualifier remains inside the uncertainty.
    # Otherwise a second assertion after the cue must not be absorbed into it.
    qualifier = re.search(r"\b(?:if|whether|how|where|what|which|when|why)\b", after, re.I)
    asserted = ASSERTED_RESULT_IN_TARGET.search(after)
    scoped_question = qualifier and (not asserted or qualifier.start() < asserted.start())
    # "Not sure a trained examiner is available" has an implied "whether".
    # Match that whole resource question, without absorbing a patient finding.
    if re.fullmatch(r"(?:a |the )?trained examiner is available", after, re.I):
        scoped_question = True
    if after and not scoped_question:
        if ASSERTED_RESULT_IN_TARGET.search(after) or re.search(r"\b(?:no|looks?|seen|found|hurts?)\b", after, re.IGNORECASE):
            return False
    return True


def hurried_action_unknown(sentence):
    """Recognise negated enquiries/checks without a fixed list of topic names.

    Full matching keeps a second sentence/clause outside this unknown action.
    Result descriptors in its target are rejected rather than being treated as
    an examination finding with no source ID. This remains a mechanical check.
    """
    match = HURRIED_ACTION_UNKNOWN.fullmatch(sentence)
    if not match:
        return False
    target = match.group('target') or ''
    # In "haven't checked where the white area was", the final copula
    # belongs to an unanswered question, not an asserted examination result.
    scoped_question = re.fullmatch(
        r"(?:where|what|which|when|how) [a-z][a-z0-9'’ -]{0,70} (?:is|was|are|were)", target, re.I)
    if scoped_question and not re.search(r"\b(?:and|but|also|plus|then)\b", target, re.I):
        return True
    return not ASSERTED_RESULT_IN_TARGET.search(target)


def missing_details(sentence):
    """Missing information, without absorbing a separate patient finding."""
    return bool(re.fullmatch(
        r"(?:still )?(?:i )?(?:don['’]?t|do not) have (?:those|these|the|any) "
        r"(?:details|readings|measurements|results)(?: yet)?", sentence, re.I))


def allow_natural_unknown(reply, legacy_check, alan_text=''):
    # A question echoed before a pure unknown answer is uncertainty, not a
    # statement that its clinical description is established.
    question_echo = re.fullmatch(r"[^.!?;\n]+\?\s*([^.!?;\n]+)[.!]?", reply.strip())
    if question_echo and conversational_unknown(question_echo.group(1).strip()):
        return True
    sentences = [re.sub(r"\s+", " ", part).strip() for part in re.split(r"[.!;\n]+", reply) if part.strip()]

    def allowed(sentence):
        question_echo = re.fullmatch(r"[^.!?;\n]+\?\s*([^.!?;\n]+)", sentence)
        if question_echo and conversational_unknown(question_echo.group(1).strip()):
            return True
        sentence = sentence.rstrip('?').rstrip()
        if (acknowledgement(sentence) or advice_acknowledgement(sentence, alan_text)
                or promised_action(sentence) or conversational_unknown(sentence)
                or SHARED_UNKNOWN.fullmatch(sentence) or FIRST_PERSON_UNKNOWN.fullmatch(sentence)
                or FIRST_PERSON_UNKNOWN_LIST.fullmatch(sentence) or HURRIED_UNKNOWN.fullmatch(sentence)
                or hurried_action_unknown(sentence) or missing_details(sentence)):
            return True
        if UNCERTAINTY.search(sentence):
            # Do not let the permissive legacy vocabulary re-admit a sentence
            # already rejected for mixing an unknown with an asserted finding.
            return False
        clauses = [part.strip() for part in sentence.split(',') if part.strip()]
        if len(clauses) > 1:
            return all(allowed(clause) for clause in clauses)
        return bool(clauses) and all(
            legacy_check(clause) or NATURAL_UNKNOWN.fullmatch(clause)
            for clause in clauses
        )

    return bool(sentences) and all(allowed(sentence) for sentence in sentences)
