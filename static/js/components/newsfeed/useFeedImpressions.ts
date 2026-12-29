import { RefObject, useCallback, useEffect, useRef } from "react";

import { useRecordFeedImpressionsMutation } from "../../ducks/newsFeed";
import type { ActivityItem } from "../../ducks/users";

const MIN_DWELL_MS = 1500;
// Dwell from which the server counts a card as a taste signal.
const TASTE_DWELL_MS = 4000;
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
 * invalidating or re-ordering the live feed. Each card is sent once: when it
 * leaves the screen or once it has been read for long enough.
 */
const useFeedImpressions = (
  containerRef: RefObject<HTMLElement | null>,
  enabled: boolean,
) => {
  const [recordImpressions] = useRecordFeedImpressionsMutation();
  const recordRef = useRef(recordImpressions);
  const pendingRef = useRef<Map<string, number>>(new Map());
  const sentRef = useRef<Set<string>>(new Set());

  useEffect(() => {
    recordRef.current = recordImpressions;
  }, [recordImpressions]);

  const queue = useCallback((key: string, dwellMs: number) => {
    if (dwellMs < MIN_DWELL_MS || sentRef.current.has(key)) return;
    sentRef.current.add(key);
    pendingRef.current.set(key, Math.round(dwellMs));
  }, []);

  const send = useCallback(() => {
    if (!pendingRef.current.size) return;
    const items = Array.from(pendingRef.current.entries()).map(
      ([key, dwell_ms]) => ({ key, dwell_ms }),
    );
    pendingRef.current.clear();
    recordRef.current({ items });
  }, []);

  const markSeen = useCallback(
    (key: string) => {
      queue(key, MIN_DWELL_MS);
      send();
    },
    [queue, send],
  );

  useEffect(() => {
    if (!enabled || typeof IntersectionObserver === "undefined") {
      return undefined;
    }
    const root = containerRef.current;
    if (!root) return undefined;
    const visibleSince = new Map<string, number>();

    const observer = new IntersectionObserver(
      (entries) => {
        const now = Date.now();
        entries.forEach((entry) => {
          const key = entry.target.getAttribute("data-impression-key");
          if (!key) return;
          if (entry.isIntersecting) {
            if (!visibleSince.has(key)) visibleSince.set(key, now);
          } else {
            const enterTime = visibleSince.get(key);
            if (enterTime !== undefined) {
              visibleSince.delete(key);
              if (!document.hidden) queue(key, now - enterTime);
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

    const queueVisible = (minDwellMs: number) => {
      const now = Date.now();
      visibleSince.forEach((enterTime, key) => {
        if (now - enterTime >= minDwellMs) queue(key, now - enterTime);
      });
    };

    const interval = window.setInterval(() => {
      if (document.hidden) return;
      queueVisible(TASTE_DWELL_MS);
      send();
    }, FLUSH_INTERVAL_MS);
    const onVisibilityChange = () => {
      if (document.hidden) {
        queueVisible(MIN_DWELL_MS);
        send();
      } else {
        const now = Date.now();
        visibleSince.forEach((_, key) => visibleSince.set(key, now));
      }
    };
    document.addEventListener("visibilitychange", onVisibilityChange);

    return () => {
      observer.disconnect();
      mutationObserver.disconnect();
      window.clearInterval(interval);
      document.removeEventListener("visibilitychange", onVisibilityChange);
      if (!document.hidden) queueVisible(MIN_DWELL_MS);
      send();
    };
  }, [containerRef, enabled, queue, send]);

  return { markSeen };
};

export default useFeedImpressions;
