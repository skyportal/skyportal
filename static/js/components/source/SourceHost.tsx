import type { ReactNode } from "react";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import Tooltip from "@mui/material/Tooltip";
import CheckIcon from "@mui/icons-material/Check";
import { showNotification } from "baselayer/components/Notifications";
import { useAppDispatch } from "../../types/hooks";
import Button from "../Button";
import {
  HostChip,
  brokerHostSummary,
  hostUrl,
  type HostSummary,
} from "../broker/BrokerHostChip";
import FieldLabel from "./FieldLabel";
import { REDSHIFT_TYPES } from "./SourceRedshift";
import {
  useAddHostMutation,
  useRemoveHostMutation,
  useUpdateSourceMutation,
} from "../../ducks/source";
import type { BrokerHost } from "../../ducks/brokers";

const sameName = (a?: string | null, b?: string | null) =>
  !!a &&
  !!b &&
  a.replace(/\s+/g, "").toLowerCase() === b.replace(/\s+/g, "").toLowerCase();

const formatKpc = (kpc: number) =>
  kpc >= 1000 ? `${(kpc / 1000).toFixed(1)} Mpc` : `${kpc.toFixed(1)} kpc`;

const validRedshiftType = (zType: string | null | undefined) =>
  REDSHIFT_TYPES.some(({ value }) => value === zType) ? zType : null;

const floatsMatch = (
  a: number | null | undefined,
  b: number | null | undefined,
) => {
  if (a == null && b == null) return true;
  if (a == null || b == null) return false;
  return Math.abs(a - b) <= 1e-9;
};

const matchesSourceRedshift = (
  source: {
    redshift?: number | null;
    redshift_error?: number | null;
    redshift_type?: string | null;
  },
  host: HostSummary,
) => {
  if (source.redshift == null || host.z == null) return false;
  return (
    floatsMatch(source.redshift, host.z) &&
    floatsMatch(source.redshift_error, host.zErr) &&
    (source.redshift_type ?? null) === validRedshiftType(host.zType)
  );
};

const hostRedshiftOrigin = (host: HostSummary) => {
  const label =
    host.catalog && host.name && host.name !== host.catalog
      ? `${host.catalog} ${host.name}`
      : host.name;
  const sourceLabel =
    host.tag ??
    (host.heading && host.heading !== "Assigned" ? host.heading : null);
  return sourceLabel ? `${sourceLabel} host (${label})` : `Host (${label})`;
};

const Group = ({ label, children }: { label: string; children: ReactNode }) => (
  <Box
    sx={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 0.5 }}
  >
    <Box
      component="span"
      sx={{ color: "text.secondary", fontSize: "0.85rem", mr: 0.25 }}
    >
      {label}
    </Box>
    {children}
  </Box>
);

interface SourceHostProps {
  source: any;
  brokerHosts: Record<string, BrokerHost> | null | undefined;
  brokerName?: string | undefined;
  isReadOnly: boolean;
}

const SetHostRedshiftButton = ({
  source,
  host,
  onDone,
}: {
  source: SourceHostProps["source"];
  host: HostSummary;
  onDone: () => void;
}) => {
  const dispatch = useAppDispatch();
  const [updateSource, { isLoading }] = useUpdateSourceMutation();
  const isCurrent = matchesSourceRedshift(source, host);

  return (
    <Button
      primary={!isCurrent}
      secondary={isCurrent}
      size="small"
      fullWidth
      disabled={isCurrent || isLoading}
      endIcon={isCurrent ? <CheckIcon fontSize="small" /> : undefined}
      data-testid="setHostRedshiftButton"
      onClick={async () => {
        const result = await updateSource({
          id: source.id,
          payload: {
            redshift: host.z,
            redshift_error: host.zErr ?? null,
            redshift_origin: hostRedshiftOrigin(host),
            redshift_type: validRedshiftType(host.zType),
          },
        });
        if ("error" in result) return;
        dispatch(showNotification("Source redshift successfully updated."));
        onDone();
      }}
    >
      {isCurrent
        ? "Current source redshift"
        : isLoading
          ? "Setting redshift..."
          : "Set as source redshift"}
    </Button>
  );
};

const SourceHost = ({
  source,
  brokerHosts,
  brokerName = "Broker",
  isReadOnly,
}: SourceHostProps) => {
  const [addHost] = useAddHostMutation();
  const [removeHost] = useRemoveHostMutation();

  const host = source.host;
  const brokerHost = brokerHosts?.[source.id];
  const nearby: string[] = isReadOnly
    ? []
    : (source.galaxies || []).filter(
        (name: string) => !sameName(name, host?.name),
      );

  const assigned: HostSummary | null = host && {
    name: host.name,
    heading: "Assigned",
    primary: true,
    z: host.redshift,
    zErr: host.redshift_error,
    sepArcsec: source.host_offset,
    distMpc: host.distmpc,
    ra: host.ra,
    dec: host.dec,
    url: hostUrl({ ra: host.ra, dec: host.dec }),
    extraRows:
      source.host_distance != null
        ? [["3D separation", formatKpc(source.host_distance)]]
        : [],
  };
  const broker = brokerHost && brokerHostSummary(brokerHost, brokerName);
  const otherBroker =
    assigned && broker && !sameName(broker.name, assigned.name);
  const suggestedBroker: HostSummary | null =
    !assigned && broker ? { ...broker, suggested: true } : null;
  const secondaryBroker: HostSummary | null =
    otherBroker && broker
      ? { ...broker, tag: undefined, heading: brokerName }
      : null;

  if (!assigned && !broker && nearby.length === 0) return null;

  return (
    <Box
      sx={{
        flexBasis: "100%",
        display: "flex",
        alignItems: "baseline",
        py: 0.5,
      }}
    >
      <FieldLabel>Host</FieldLabel>
      <Box
        sx={{
          display: "flex",
          flexWrap: "wrap",
          alignItems: "center",
          columnGap: 2,
          rowGap: 1,
        }}
      >
        {assigned && (
          <HostChip
            host={assigned}
            testId="assignedHostChip"
            onDelete={isReadOnly ? undefined : () => removeHost(source.id)}
            popoverAction={
              !isReadOnly && assigned.z != null
                ? (close) => (
                    <SetHostRedshiftButton
                      source={source}
                      host={assigned}
                      onDone={close}
                    />
                  )
                : undefined
            }
          />
        )}
        {suggestedBroker && (
          <HostChip
            host={suggestedBroker}
            testId="brokerHostChip"
            popoverAction={
              !isReadOnly && suggestedBroker.z != null
                ? (close) => (
                    <SetHostRedshiftButton
                      source={source}
                      host={suggestedBroker}
                      onDone={close}
                    />
                  )
                : undefined
            }
          />
        )}
        {secondaryBroker && (
          <Group label={brokerName}>
            <HostChip
              host={secondaryBroker}
              testId="brokerHostChip"
              popoverAction={
                !isReadOnly && secondaryBroker.z != null
                  ? (close) => (
                      <SetHostRedshiftButton
                        source={source}
                        host={secondaryBroker}
                        onDone={close}
                      />
                    )
                  : undefined
              }
            />
          </Group>
        )}
        {nearby.length > 0 && (
          <Group label="Nearby">
            {nearby.map((name) => (
              <Tooltip key={name} title="Set as host">
                <Chip
                  size="small"
                  variant="outlined"
                  label={name}
                  onClick={() =>
                    addHost({ id: source.id, formData: { galaxyName: name } })
                  }
                  sx={{ borderStyle: "dashed", color: "text.secondary" }}
                />
              </Tooltip>
            ))}
          </Group>
        )}
      </Box>
    </Box>
  );
};

export default SourceHost;
