"""Read-only generation routing after review; never accesses a forecast endpoint."""
import os
from datetime import datetime, timedelta
from review_bot import Store, BALI, generation_open


def needed(state, now, mode='auto', manual=False):
    if mode == 'review' or manual or not state['started'] or not generation_open(now):
        return False
    target = (now + timedelta(days=1)).date().isoformat()
    report = state['reports'].get(target)
    # A saved draft can still need remembered feedback or delivery. It is not
    # equivalent to completed generation, and resuming it must not refetch data.
    return report is None or report['status'] == 'draft'


if __name__ == '__main__':
    state = Store('review-state/state.json').data
    result = needed(state, datetime.now(BALI), os.environ.get('SURF_RUN_MODE', 'auto'),
                    os.environ.get('SURF_RESEND_PUBLISHED') == 'true'
                    or os.environ.get('SURF_MOVE_REVIEW_CHAT') == 'true')
    with open(os.environ['GITHUB_OUTPUT'], 'a') as output:
        output.write('needed=' + str(result).lower() + '\n')
    print('Generation path: ' + ('needed' if result else 'not needed; saved-data review only'))
