"""Shared gateway/simulation ordering. Smaller ranks dispatch first."""
import math

CLASSES = {'customer': 0, 'staff': 1, 'routine': 2}
POLICIES = ('fifo', 'priority', 'aging', 'deadline')


def validate(policy, aging_interval, deadline_window=60.):
    if policy not in POLICIES:
        raise ValueError('unknown policy')
    if not math.isfinite(aging_interval) or aging_interval <= 0:
        raise ValueError('aging_interval must be finite and positive')
    if not math.isfinite(deadline_window) or deadline_window <= 0:
        raise ValueError('deadline_window must be finite and positive')


def rank(item, now, policy='fifo', aging_interval=450., deadline_window=60.):
    """Urgent staff precede aged classes; earliest deadline/FIFO break ties."""
    priority = 0 if policy == 'fifo' else CLASSES[item['service_class']]
    if policy in ('aging', 'deadline'):
        priority = max(0, priority-int(max(0., now-item['arrival'])/aging_interval))
    deadline = item.get('completion_deadline')
    urgent = (policy == 'deadline' and item['service_class'] == 'staff'
              and deadline is not None and 0 <= deadline-now <= deadline_window)
    if urgent:
        priority = -1
    return priority, deadline if urgent else item['arrival'], item['arrival'], item['sequence']
