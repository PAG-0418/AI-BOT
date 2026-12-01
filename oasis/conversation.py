"""Conservative deterministic social intents; hotel questions still use semantic RAG."""
import re
import unicodedata
from difflib import SequenceMatcher

TEXT = {
 'greeting': {
  'en': 'Hello! 👋 Happy to help. What would you like to know about our rooms or your stay?',
  'ro': 'Bună ziua! 👋 Cu drag vă ajut. Ce doriți să aflați despre camere sau sejur?',
  'ru': 'Здравствуйте! 👋 Рад помочь. Что хотите узнать о номерах или проживании?'},
 'thanks': {'en': "You're welcome! Feel free to ask if you need anything else.", 'ro': 'Cu plăcere! Dacă mai aveți întrebări, sunt aici să vă ajut.', 'ru': 'Пожалуйста! Если появятся вопросы, обращайтесь.'},
 'farewell': {'en': 'Goodbye! Feel free to return if you have questions about your stay.', 'ro': 'La revedere! Reveniți oricând cu întrebări despre sejur.', 'ru': 'До свидания! Возвращайтесь, если появятся вопросы о проживании.'},
 'wellbeing': {'en': "Thank you for asking! 😊 I'm ready to help. What would you like to know?", 'ro': 'Mulțumesc de întrebare! 😊 Sunt gata să vă ajut. Ce doriți să aflați?', 'ru': 'Спасибо, всё хорошо! 😊 Чем могу помочь вам сегодня?'},
 'abuse': {'en': "I'm sorry that wasn't helpful. Try asking more specifically about your stay — I'll do my best to help.", 'ro': 'Îmi pare rău că răspunsul nu v-a ajutat. Încercați să precizați întrebarea despre sejur — voi încerca să vă ajut.', 'ru': 'Жаль, что мой ответ оказался бесполезным. Попробуйте уточнить вопрос о проживании — я постараюсь помочь.'},
 'unknown': {'en': "I'm sorry, I don't have reliable information about that yet. Please check with the hotel staff.", 'ro': 'Îmi pare rău, momentan nu am informații sigure despre acest lucru. Vă rog să verificați cu personalul hotelului.', 'ru': 'Извините, у меня пока нет точной информации по этому вопросу. Лучше уточнить её у сотрудников гостиницы.'},
 'amenities': {'en': "I can't confirm that service. Please check with the hotel staff before planning your stay.", 'ro': 'Nu pot confirma acest serviciu. Vă rog să verificați cu personalul hotelului înainte de a planifica sejurul.', 'ru': 'Пока не могу подтвердить эту услугу. Лучше уточнить у сотрудников гостиницы перед поездкой.'},
 'contact': {'en': "I don't have confirmed contact details or arrival times. Please check with the hotel staff.", 'ro': 'Nu am date de contact sau ore de cazare confirmate. Vă rog să le verificați cu personalul hotelului.', 'ru': 'У меня пока нет подтверждённых контактов или времени заезда. Уточните их у сотрудников гостиницы.'},
 'live': {'en': 'For current prices and available rooms, choose your dates and guests in the catalogue or booking form.', 'ro': 'Pentru prețuri actuale și camere disponibile, selectați datele și oaspeții în catalog sau în formularul de rezervare.', 'ru': 'Чтобы узнать актуальную цену и свободные номера, выберите даты и гостей в каталоге или форме бронирования.'},
 'scope': {'en': 'I can help with questions about Oasis of Comfort and your stay. What would you like to know about the hotel?', 'ro': 'Vă pot ajuta cu întrebări despre Oasis of Comfort și sejur. Ce doriți să aflați despre hotel?', 'ru': 'Я помогаю с вопросами об Oasis of Comfort и проживании. Что вы хотели бы узнать о гостинице?'}
}

PHRASES = {
 'greeting': ['hi','hello','hey','good morning','good evening','hello there','hi there','привет','привети','приветик','здравствуйте','здравствуй','доброе утро','добрый день','добрый вечер','всем привет','salut','bună','bună ziua','bună dimineața','bună seara','salutare'],
 'thanks': ['thanks','thank you','thank you very much','thanks a lot','many thanks','спасибо','большое спасибо','спасибо большое','благодарю','огромное спасибо','mulțumesc','mulțumesc mult','mersi','vă mulțumesc'],
 'farewell': ['bye','goodbye','see you','bye bye','пока','до свидания','всего доброго','до встречи','la revedere','pa','pe curând'],
 'wellbeing': ['how are you','how are you doing','how is it going','как дела','как ты','как ваши дела','как у тебя дела','ce mai faci','ce faceți','cum ești']
}


def normalized(text):
    text=unicodedata.normalize('NFKD',text.casefold())
    text=''.join(c for c in text if not unicodedata.combining(c))
    return ' '.join(re.findall(r'[^\W_]+',text,flags=re.UNICODE))


def classify(message):
    value=normalized(message)
    # Full-utterance matching only: "hello + hotel question" cannot be swallowed.
    if len(value)<=70:
        for intent,phrases in PHRASES.items():
            for phrase in phrases:
                phrase=normalized(phrase)
                if value==phrase:return intent
                if len(phrase)>=5 and len(value.split())==len(phrase.split()) and abs(len(value)-len(phrase))<=1:
                    if SequenceMatcher(None,value,phrase).ratio()>=.82:return intent
    if re.match(r'^(please |пожалуйста |te rog )?(insult|оскорби|jigneste)\b',value):return 'abuse'
    hotel=re.search(r'(?iu)\b(room|rooms|hotel|deluxe|standard|suite|guest|guests|booking|reservation|children|price|camera|camere|cameră|oaspeți|copii|rezerv|номер\w*|гост\w*|дете\w*|дети|брон\w*|бронир\w*|цен\w*)',message)
    rude=re.search(r'(?iu)\b(stupid|idiot|useless|fuck\w*|shit\w*|туп\w*|идиот\w*|дурак\w*|бляд\w*|хуй\w*|нахуй|сука|отстань|prost\w*|idiot\w*|dracu\w*|naibii)\b|ты ничего не знаешь|nu stii nimic|you know nothing|insult|оскорб\w*|jigne',normalized(message))
    if rude and not hotel:return 'abuse'
    return None


def unknown_kind(message,documents=()):
    if 'unknown-contact' in documents:return 'contact'
    if 'unknown-services' in documents:return 'amenities'
    value=normalized(message)
    if re.search(r'\b(today|tonight|tomorrow|available|availability|current|price|prices|cost|сегодня|завтра|сейчас|цен\w*|стоим\w*|актуаль\w*|свобод\w*|disponibil\w*|pret\w*|astazi|maine)\b',value):return 'live'
    if re.search(r'\b(code|python|javascript|program|politic\w*|weather|allied|testing|программ\w*|политик\w*|погод\w*)\b',value):return 'scope'
    return 'unknown'
