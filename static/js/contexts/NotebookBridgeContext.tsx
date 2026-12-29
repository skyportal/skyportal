import {
  ReactNode,
  createContext,
  useCallback,
  useContext,
  useMemo,
  useRef,
  useState,
} from "react";

export interface NotebookCellContext {
  cell_type: "markdown" | "code";
  source: string;
  output?: string;
  error?: string;
}

export interface NotebookContextSnapshot {
  obj_id: string;
  kernel_status: string;
  cells: NotebookCellContext[];
}

export interface NotebookCellInsertion {
  obj_id: string;
  title?: string | null;
  description?: string | null;
  code: string;
  run?: boolean;
}

export interface NotebookBridgeRegistration {
  getContext: () => NotebookContextSnapshot;
  insertCell: (insertion: NotebookCellInsertion) => void;
}

interface NotebookBridgeState {
  activeObjId: string | null;
  registerNotebook: (
    objId: string,
    registration: NotebookBridgeRegistration,
  ) => () => void;
  getNotebookContext: (objId?: string | null) => NotebookContextSnapshot | null;
  proposeInsert: (insertion: NotebookCellInsertion) => boolean;
}

const NotebookBridgeContext = createContext<NotebookBridgeState | null>(null);

export const NotebookBridgeProvider = ({
  children,
}: {
  children: ReactNode;
}) => {
  const [activeObjId, setActiveObjId] = useState<string | null>(null);
  const activeRef = useRef<{
    objId: string;
    registration: NotebookBridgeRegistration;
  } | null>(null);
  const queuedRef = useRef<Record<string, NotebookCellInsertion[]>>({});

  const registerNotebook = useCallback(
    (objId: string, registration: NotebookBridgeRegistration) => {
      activeRef.current = { objId, registration };
      setActiveObjId(objId);

      const pending = queuedRef.current[objId];
      if (pending?.length) {
        delete queuedRef.current[objId];
        for (const item of pending) {
          registration.insertCell(item);
        }
      }

      return () => {
        if (activeRef.current?.registration === registration) {
          activeRef.current = null;
          setActiveObjId(null);
        }
      };
    },
    [],
  );

  const getNotebookContext = useCallback((objId?: string | null) => {
    const active = activeRef.current;
    if (!active) return null;
    if (objId && active.objId !== objId) return null;
    return active.registration.getContext();
  }, []);

  const proposeInsert = useCallback((insertion: NotebookCellInsertion) => {
    const active = activeRef.current;
    if (active && active.objId === insertion.obj_id) {
      active.registration.insertCell(insertion);
      return true;
    }
    const existing = queuedRef.current[insertion.obj_id] ?? [];
    queuedRef.current[insertion.obj_id] = [...existing, insertion];
    return false;
  }, []);

  const value = useMemo<NotebookBridgeState>(
    () => ({
      activeObjId,
      registerNotebook,
      getNotebookContext,
      proposeInsert,
    }),
    [activeObjId, registerNotebook, getNotebookContext, proposeInsert],
  );

  return (
    <NotebookBridgeContext.Provider value={value}>
      {children}
    </NotebookBridgeContext.Provider>
  );
};

export const useNotebookBridge = (): NotebookBridgeState => {
  const ctx = useContext(NotebookBridgeContext);
  if (ctx === null) {
    throw new Error(
      "useNotebookBridge must be used inside a NotebookBridgeProvider",
    );
  }
  return ctx;
};
