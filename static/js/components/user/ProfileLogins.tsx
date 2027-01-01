import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";

import { useGetConfigQuery } from "../../ducks/config";
import {
  ProfileLogin,
  useDeleteLoginMutation,
  useGetProfileQuery,
} from "../../ducks/profile";
import Button from "../Button";
import { field } from "./ProfileFields";

interface AuthBackend {
  name: string;
  label: string;
}

const providerLabel = (backends: AuthBackend[], name: string) =>
  backends
    .find((backend) => backend.name === name)
    ?.label.replace(/^Sign in with /, "") ?? name;

const loginLabel = (backends: AuthBackend[], login: ProfileLogin) => {
  const provider = providerLabel(backends, login.provider);
  return login.account ? `${provider} · ${login.account}` : provider;
};

const ProfileLogins = () => {
  const logins = useGetProfileQuery().data?.logins;
  const backends: AuthBackend[] =
    (useGetConfigQuery().data as any)?.authBackends ?? [];
  const [deleteLogin] = useDeleteLoginMutation();

  if (!logins || !backends.length) return null;

  const linked = new Set(logins.map((login) => login.provider));

  return field(
    "Logins",
    <Box
      component="span"
      sx={{
        display: "inline-flex",
        flexWrap: "wrap",
        alignItems: "center",
        gap: 0.5,
      }}
    >
      {logins.map((login) => (
        <Chip
          key={login.id}
          size="small"
          label={loginLabel(backends, login)}
          onDelete={logins.length > 1 ? () => deleteLogin(login.id) : undefined}
        />
      ))}
      {backends.map((backend) => {
        const name = providerLabel(backends, backend.name);
        const alreadyLinked = linked.has(backend.name);
        return (
          <Button
            key={backend.name}
            secondary
            size="small"
            href={`/login/${backend.name}/?next=/profile`}
            sx={{ py: 0, minHeight: 24, lineHeight: 1.5 }}
          >
            {alreadyLinked ? `Link another ${name}` : `Link ${name}`}
          </Button>
        );
      })}
    </Box>,
  );
};

export default ProfileLogins;
