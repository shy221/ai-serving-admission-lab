"""Shared gateway/simulation ordering. Smaller ranks dispatch first."""
import math

CLASSES = {'customer': 0, 'staff': 1, 'routine': 2}
POLICIES = ('fifo', 'priority', 'aging')


def validate(policy, aging_interval):
    if policy not in POLICIES:
        raise ValueError('unknown policy')
    if not math.isfinite(aging_interval) or aging_interval <= 0:
        raise ValueError('aging_interval must be finite and positive')


def rank(item, now, policy='fifo', aging_interval=450.):
    """Aging promotes one class level per interval; FIFO breaks all ties."""
    priority = 0 if policy == 'fifo' else CLASSES[item['service_class']]
    if policy == 'aging':
        priority = max(0, priority-int(max(0., now-item['arrival'])/aging_interval))
    return priority, item['arrival'], item['sequence']
