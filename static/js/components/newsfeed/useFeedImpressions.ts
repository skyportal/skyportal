import { RefObject, useCallback, useEffect, useRef } from "react";

import { useRecordFeedImpressionsMutation } from "../../ducks/newsFeed";
import type { ActivityItem } from "../../ducks/users";

const MIN_DWELL_MS = 1500;
const FLUSH_INTERVAL_MS = 5000;

export const feedImpressionKey = (item: ActivityItem): string | null => {
  if (item.astronote?.astronote_id) {
    return `astronote:${item.astronote.astronote_id}`;
  }
  if (item.gcn?.dateobs) {
    return `gcn:${item.gcn.dateobs}`;
  }
  if (item.obj_id) {
    return `source:${item.obj_id}`;
  }
  return null;
};

/**
 * Observe rendered feed cards via IntersectionObserver and batch scroll-past
 * impressions (key + dwell duration) to `/api/newsfeed/impressions` without
 * invalidating or re-ordering the live feed.
 */
const useFeedImpressions = (
  containerRef: RefObject<HTMLElement | null>,
  enabled: boolean,
  observeVersion: number,
) => {
  const [recordImpressions] = useRecordFeedImpressionsMutation();
  const recordRef = useRef(recordImpressions);
  const visibleSinceRef = useRef<Map<string, number>>(new Map());
  const pendingRef = useRef<Map<string, number>>(new Map());

  useEffect(() => {
    recordRef.current = recordImpressions;
  }, [recordImpressions]);

  const queueDwell = useCallback((key: string, dwellMs: number) => {
    if (dwellMs < MIN_DWELL_MS) return;
    const prev = pendingRef.current.get(key) ?? 0;
    pendingRef.current.set(key, Math.max(prev, Math.round(dwellMs)));
  }, []);

  const flush = useCallback(() => {
    const now = Date.now();
    // Snapshot currently visible cards that have already met the dwell threshold
    // while keeping them tracked in case the user keeps reading them.
    visibleSinceRef.current.forEach((enterTime, key) => {
      const dwell = now - enterTime;
      if (dwell >= MIN_DWELL_MS) {
        queueDwell(key, dwell);
      }
    });
    if (!pendingRef.current.size) return;
    const items = Array.from(pendingRef.current.entries()).map(
      ([key, dwell_ms]) => ({ key, dwell_ms }),
    );
    pendingRef.current.clear();
    recordRef.current({ items });
  }, [queueDwell]);

  const markSeen = useCallback(
    (key: string | null, dwellMs = 4000) => {
      if (!key) return;
      queueDwell(key, dwellMs);
    },
    [queueDwell],
  );

  useEffect(() => {
    if (!enabled || typeof IntersectionObserver === "undefined") {
      return undefined;
    }
    const root = containerRef.current;
    if (!root) return undefined;
    const visibleSince = visibleSinceRef.current;

    const observer = new IntersectionObserver(
      (entries) => {
        const now = Date.now();
        entries.forEach((entry) => {
          const key = entry.target.getAttribute("data-impression-key");
          if (!key) return;
          if (entry.isIntersecting) {
            if (!visibleSince.has(key)) {
              visibleSince.set(key, now);
            }
          } else {
            const enterTime = visibleSince.get(key);
            if (enterTime !== undefined) {
              visibleSince.delete(key);
              queueDwell(key, now - enterTime);
            }
          }
        });
      },
      { threshold: 0.5 },
    );

    const observeNodes = () => {
      root
        .querySelectorAll<HTMLElement>("[data-impression-key]")
        .forEach((node) => observer.observe(node));
    };
    observeNodes();

    const mutationObserver = new MutationObserver(observeNodes);
    mutationObserver.observe(root, { childList: true, subtree: true });

    const interval = window.setInterval(flush, FLUSH_INTERVAL_MS);
    const onVisibilityChange = () => {
      if (document.visibilityState === "hidden") {
        flush();
      }
    };
    document.addEventListener("visibilitychange", onVisibilityChange);

    return () => {
      observer.disconnect();
      mutationObserver.disconnect();
      window.clearInterval(interval);
      document.removeEventListener("visibilitychange", onVisibilityChange);
      flush();
      visibleSince.clear();
    };
  }, [containerRef, enabled, observeVersion, flush, queueDwell]);

  return { markSeen };
};

export default useFeedImpressions;
