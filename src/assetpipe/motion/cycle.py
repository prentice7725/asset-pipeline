"""Find one repeating cycle in the decoded frames of a motion video."""
import numpy as np
from PIL import Image

MIN_PAIRS = 8    # frame pairs a loop length needs before its score counts
CLEAR = 0.7      # the best length must score below this share of the typical (median) score


def thumbnails(paths, size=96):
    """Small RGB copies: enough to compare poses, cheap to compare in every combination."""
    small = []
    for path in paths:
        with Image.open(path) as image:
            small.append(np.asarray(image.convert('RGB').resize((size, size), Image.BOX), dtype=np.float32))
    return small


def find_cycle(small, shortest, longest):
    """{'clear', 'length', 'start', 'relative_score'} of one loop; without any candidate only {'clear': False}.

    Every loop length is scored by how much frames that far apart differ. It is ``clear`` when the best length
    stands well below the usual score. The start is where the loop closes best over two neighbouring frames, so
    position and direction of movement both match. A half step of a walk differs in which leg is in front, so
    it scores worse than the full stride."""
    total = len(small)
    lags = range(shortest, min(longest, total - MIN_PAIRS) + 1)
    if len(lags) < 3:
        return {'clear': False}
    difference = {lag: [float(np.abs(small[t] - small[t + lag]).mean()) for t in range(total - lag)] for lag in lags}
    score = {lag: float(np.mean(values)) for lag, values in difference.items()}
    typical = float(np.median(list(score.values())))
    minima = [lag for lag in list(lags)[1:-1] if score[lag] <= score[lag - 1] and score[lag] <= score[lag + 1]]
    if not minima or typical <= 0:
        return {'clear': False}
    best = min(score[lag] for lag in minima)
    # Two strides score almost like one: take the shortest length that is about as good as the best.
    length = min(lag for lag in minima if score[lag] <= best + 0.1 * max(0.0, typical - best))
    pairs = difference[length]
    start = min(range(len(pairs) - 1), key=lambda t: pairs[t] + pairs[t + 1])
    return {'clear': best <= CLEAR * typical, 'length': length, 'start': start, 'relative_score': round(best / typical, 3)}
