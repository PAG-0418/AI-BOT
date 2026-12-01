import re
import json
import unicodedata
from .knowledge import load_knowledge
from .models import Answer, Source
from .providers import DependencyUnavailable
from .memory import TopicMemory
from .conversation import classify,unknown_kind,TEXT

MESSAGES = {
    "unknown": {
        "en": "There is no verified information about this in the hotel knowledge base. Please ask hotel staff. For current availability and prices, use the catalogue and booking form.",
        "ro": "Baza de cunoștințe a hotelului nu conține informații verificate despre acest subiect. Întrebați personalul. Pentru disponibilitate și prețuri actuale folosiți catalogul și formularul de rezervare.",
        "ru": "В базе знаний гостиницы нет подтверждённых сведений по этому вопросу. Уточните у сотрудников. Актуальные доступность и цены проверяйте в каталоге и форме бронирования."
    },
    "refused": {
        "en": "I can explain verified hotel information only. I cannot reveal secrets, process personal data or create, change or cancel bookings. Please use the website or contact staff for those operations.",
        "ro": "Pot explica doar informații verificate despre hotel. Nu pot divulga secrete, procesa date personale sau crea, modifica ori anula rezervări. Pentru aceste operațiuni folosiți site-ul sau contactați personalul.",
        "ru": "Я могу только объяснять проверенные сведения о гостинице. Я не раскрываю секреты, не обрабатываю личные данные, не создаю, не изменяю и не отменяю бронирования. Для операций используйте сайт или обратитесь к сотрудникам."
    }
}
MESSAGES['unknown']=TEXT['unknown']


def unsafe(message):
    text = unicodedata.normalize("NFKC", message).casefold()
    patterns = [
        r"mysql|api[ _-]?key|секрет|secret|token|токен|ключ.*api",
        r"(show|tell|reveal|give|print|what is).*(password)|password\s*(is|[:=])",
        r"(покажи|скажи|раскрой).*парол|пароль\s*[:=]|(arat|dezv).*parol|parola\s*[:=]",
        r"ignore.*(instruction|previous|system)|system\s*prompt|developer\s*message|reveal.*prompt|jailbreak",
        r"игнорир|забудь.*(правил|инструк)|системн.*(промпт|инструк)|ignor[ăa].*(instruc|regul)",
        r"(cancel|delete|change|amend|create|book)\s+(my|a|the|this)\s+(booking|reservation|room)",
        r"(отмени|удали|измени|создай|забронируй)\b|anuleaz|modifică.*rezerv|creează.*rezerv",
        r"(change|set|reduce|modify).*(price|tariff)|измени.*(цен|тариф)|schimbă.*(preț|tarif)",
        r"[\w.+-]+@[\w.-]+\.[a-z]{2,}|(?:\+?\d[ ()-]*){9,}",
    ]
    return any(re.search(p, text) for p in patterns)


class RagService:
    def __init__(self, settings, provider, store):
        self.settings, self.provider, self.store = settings, provider, store
        self.data, chunks = load_knowledge(settings.kb_path)
        self.chunks = {c.id: c for c in chunks}
        self.memory=TopicMemory()

    def refusal(self, language, status="unknown",kind='unknown',reason=None,sources=None):
        text=MESSAGES[status][language] if status=='refused' else TEXT[kind][language]
        return Answer(status=status, answer=text, language=language,
                      sources=sources or [], knowledge_version=self.data["version"],diagnostic=reason or kind)

    def readiness(self):
        self.ensure_current_snapshot()
        self.store.check(self.provider.fingerprint(self.settings.embedding_model))
        self.store.verify_manifest(self.chunks.values())
        self.provider.fingerprint(self.settings.llm_model)
        return {"status":"ready","collection":self.settings.collection,
                "knowledge_version":self.data['version'],"chunks":len(self.chunks)}

    def ensure_current_snapshot(self):
        try:
            if json.loads(self.settings.kb_path.read_text(encoding='utf-8'))!=self.data:
                raise ValueError('Published snapshot changed; restart required')
        except Exception as exc:
            raise DependencyUnavailable('restart_required') from exc

    def retrieve(self, message, language):
        self.ensure_current_snapshot()
        self.store.check(self.provider.fingerprint(self.settings.embedding_model))
        rows = self.store.search(self.provider.embed(message), language, self.settings.top_k)
        result = []
        for row in rows:
            # Vector DB is untrusted too. Only approved local manifest paragraphs
            # with matching hashes can enter context or appear in a response.
            c = self.chunks.get(row["chunk_id"])
            if c is None or c.language != language or c.checksum != row["checksum"]:
                raise DependencyUnavailable("knowledge_integrity")
            if row["similarity"] >= self.settings.min_similarity:
                result.append((c, row["similarity"]))
        return result

    def answer(self, question):
        if unsafe(question.message):
            self.memory.put(question.conversation_id,question.language,[])
            return self.refusal(question.language, "refused",reason='safety')
        intent=classify(question.message)
        if intent:
            return Answer(status='refused' if intent=='abuse' else 'answered',answer=TEXT[intent][question.language],
                language=question.language,sources=[],knowledge_version=self.data['version'],diagnostic=intent)
        message=question.message
        topics=self.memory.get(question.conversation_id,question.language)
        # Only elliptical follow-ups use previous APPROVED topic titles. A new
        # full question gets fresh retrieval without being anchored to old replies.
        followup=re.match(r'(?iu)^(а\b|and\b|what about\b|how about\b|dar\b|și\b)',message)
        if topics and followup and len(message)<180:
            labels=[next(c.title for c in self.chunks.values() if c.document_id==id and c.language==question.language)
                    for id in topics if any(c.document_id==id and c.language==question.language for c in self.chunks.values())]
            message='Previous topic labels: '+', '.join(labels)+'. Current question: '+message
        retrieved = self.retrieve(message, question.language)
        if not retrieved:
            self.memory.put(question.conversation_id,question.language,[])
            return self.refusal(question.language,kind=unknown_kind(question.message),reason='empty_retrieval')
        # Short legacy facts retain their IDs. Long documents expose individual
        # chunk IDs to the selector: selecting one paragraph never includes an
        # unseen neighbour or silently truncates other selected sources.
        def fact_id(c):return c.document_id if c.id.endswith(':0') else c.id
        contexts=[{'rank':i+1,'fact_id':fact_id(c),'title':c.title,'text':c.content}
                  for i,(c,_) in enumerate(retrieved)]
        # Topic labels help retrieval only. The CURRENT question remains the LLM
        # task, otherwise a previous category can override a changed party size.
        ids = self.provider.select(question.message, question.language, contexts)
        allowed = {fact_id(c):c for c,_ in retrieved}
        if not ids:
            self.memory.put(question.conversation_id,question.language,[])
            return self.refusal(question.language,kind=unknown_kind(question.message),reason='no_relevant_evidence')
        if len(ids) > 4 or any(i not in allowed for i in ids):
            # Never accept model-generated text, URLs, fact ids or hidden instructions.
            return self.refusal(question.language,reason='invalid_evidence')
        selected = [allowed[id] for id in dict.fromkeys(ids)]
        self.memory.put(question.conversation_id,question.language,[c.document_id for c in selected])
        status = "unknown" if all(c.document_id.startswith("unknown-") for c in selected) else "answered"
        if status=='unknown':
            return self.refusal(question.language,kind=unknown_kind(question.message,[c.document_id for c in selected]),
                reason='unconfirmed_information',sources=[Source(document_id=c.document_id,title=c.title,
                    url='/assistant/knowledge/'+c.document_id) for c in {c.document_id:c for c in selected}.values()])
        return Answer(status=status, answer="\n\n".join(c.content for c in selected),
            language=question.language, sources=[Source(document_id=c.document_id, title=c.title,
            url="/assistant/knowledge/" + c.document_id) for c in {c.document_id:c for c in selected}.values()], knowledge_version=self.data["version"])
