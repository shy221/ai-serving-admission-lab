"""Versioned fictional pet-pharmacy workload; no patient data or live retrieval."""
from fractions import Fraction
import hashlib
import json
import random

VERSION = 'pet-pharmacy-v1'
CATALOG = [
    'Fictional stock record: product PET-A, available units 12, reserved units 3.',
    'Fictional stock record: product PET-B, available units 2, reserved units 2.',
    'Fictional stock record: product PET-C, available units 0, reserved units 0.',
    'Fictional order: ORD-100, prescription clarification pending; no dispatch date confirmed.',
    'Fictional workflow: pharmacy staff must confirm unresolved prescription details with the prescriber.',
    'Fictional policy: do not infer medical suitability, substitutions, dosage, or missing prescription facts.',
]
TASKS = {
    'customer': [
        'Answer a waiting customer: what inventory information is available for PET-A?',
        'Answer a waiting customer: explain the recorded status of ORD-100 without promising a date.',
        'Answer a waiting customer: explain why staff must confirm the pending prescription detail.',
    ],
    'staff': [
        'Prepare a staff handoff listing unresolved order facts and questions for the prescriber.',
        'Summarize which recorded orders need follow-up; do not invent contact details or clinical advice.',
        'Prepare a concise callback task list using only the supplied workflow and order records.',
    ],
    'routine': [
        'Summarize the supplied stock exceptions for a routine operational report.',
        'Write an end-of-shift inventory handoff from the supplied database results.',
        'Summarize reserved versus available inventory; do not make purchasing or medical decisions.',
    ],
}


def prompt(service_class, input_size, output_size, variant):
    task=TASKS[service_class][variant % len(TASKS[service_class])]
    records=CATALOG[:3] if input_size=='short' else CATALOG*6
    style='Answer briefly in at most two sentences.' if output_size=='short' else 'Use a structured explanation with facts, unknowns, and next workflow steps.'
    return ('Synthetic pet-pharmacy operations exercise. Use only supplied records. '
            'Do not provide medical advice.\nTask: '+task+'\nRecords:\n'+'\n'.join(records)+'\n'+style)


def workload(seed=0, customer_share=.6):
    if not 0 <= customer_share <= 1:
        raise ValueError('customer_share must be between zero and one')
    rng=random.Random(seed)
    rows=[]
    # One hour of simulated business time; a 30-minute overload interval.
    for start,end,rate in [(0,600,Fraction(1,5)),(600,2400,Fraction(4,5)),(2400,3600,Fraction(1,5))]:
        t=Fraction(start)
        while t < end:
            draw=rng.random()
            cls='customer' if draw<customer_share else 'staff' if draw<customer_share+(1-customer_share)/2 else 'routine'
            input_size='short' if rng.random()<.5 else 'long'
            output_size='short' if rng.random()<.5 else 'long'
            prefill=.5 if input_size=='short' else 2.
            decode=1.5 if output_size=='short' else 5.
            rows.append(dict(id=len(rows),sequence=len(rows),arrival=float(t),service_class=cls,
                input_size=input_size,output_size=output_size,max_tokens=32 if output_size=='short' else 128,
                prompt_variant=rng.randrange(3),prefill=prefill,service=prefill+decode,
                completion_deadline=float(t)+300 if cls=='staff' else None))
            t+=1/rate
    return rows


def fingerprint(rows):
    return hashlib.sha256(json.dumps(rows,sort_keys=True,separators=(',',':')).encode()).hexdigest()
