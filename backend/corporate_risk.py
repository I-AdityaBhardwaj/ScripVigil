"""Headline-based triage, not findings of misconduct or a calibrated risk probability."""
import re
from database import rows
RULES = [
 ('Insolvency / default', 'High', r'\b(?:insolvency|bankruptcy|debt default|payment default|defaults on|liquidation)\b'),
 ('Financial distress', 'High', r'\b(?:financial crisis|financial distress|liquidity crisis|cash crunch|unable to pay|flights come to a halt)\b'),
 ('Reported fraud / accounting concern', 'High', r'\b(?:fraud|accounting irregularities|accounting scandal|misappropriation)\b'),
 ('Regulatory / governance concern', 'Watch', r'\b(?:regulatory investigation|sebi probe|auditor resign\w*|regulatory penalty|regulatory action)\b'),
 ('Capital raising', 'Context', r'\b(?:raises?|raising|to raise|debentures|rights issue|fundraising)\b'),
 ('Corporate results', 'Context', r'\b(?:quarterly results|quarterly profit|earnings|revenue)\b'),
]
def events(title):
    return [{'category':category,'priority':priority,'phrase':m.group(0)} for category,priority,pattern in RULES if (m:=re.search(pattern,title,re.I))]

def assess(article, ids, title_ids, relevant):
    found=events(article['title']) if relevant else []
    # Do not attribute an event to a company merely because it is mentioned.
    return {'events':found,'attribution':'single headline match' if len(ids)==1 and ids==title_ids else 'uncertain', 'review_required':bool(found), 'notice':'Headline signals only; verify original disclosure, context, negation and attribution.'}

def market_context(company_id):
    return rows('''SELECT r.as_of,r.score,r.classification,r.z,r.volume_ratio,r.provider,s.symbol,s.exchange FROM results r JOIN securities s USING(symbol) WHERE s.isin=? AND r.score IS NOT NULL AND r.as_of IS NOT NULL ORDER BY r.as_of DESC,r.id DESC LIMIT 1''',(company_id,))
