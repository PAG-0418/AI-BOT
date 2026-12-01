"""Offline text parsing only: TOML front matter, never fetches links or crawls files/."""
import re
import tomllib


def parse_markdown(text):
    if len(text)>18000 or not text.startswith('+++\n'):raise ValueError('TOML front matter required')
    parts=text.split('+++',2)
    if len(parts)!=3:raise ValueError('Incomplete front matter')
    meta=tomllib.loads(parts[1]);body=parts[2].strip()
    if set(meta)!={'id','language','title','source'} or meta['language'] not in ('en','ro','ru'):
        raise ValueError('Explicit source and supported language required')
    if not body or re.search(r'<\s*(script|iframe|object)\b',body,re.I):raise ValueError('Invalid knowledge text')
    # Keep heading and its paragraphs as semantic units. A heading alone is not
    # searchable knowledge; attach it to the first following paragraph.
    body=re.sub(r'(?m)^#{1,6}\s+(.+)\n\s*\n',r'\1\n',body)
    body=re.sub(r'(?m)^#{1,6}\s+', '',body)
    return meta,body


def import_bundle(files):
    if set(files)!={'en','ro','ru'}:raise ValueError('All three translations required')
    result={'title':{},'text':{}}
    for language,text in files.items():
        meta,body=parse_markdown(text)
        if meta['language']!=language:raise ValueError('Language metadata mismatch')
        if 'id' in result and (result['id']!=meta['id'] or result['source']!=meta['source']):
            raise ValueError('Stable ID/source must match across translations')
        result.update(id=meta['id'],source=meta['source'])
        result['title'][language]=meta['title'];result['text'][language]=body
    return result
