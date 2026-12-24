import Box from "@mui/material/Box";

import { useGetConfigQuery } from "../../ducks/config";
import { useGetGroupsQuery } from "../../ducks/groups";
import { useGetProfileQuery } from "../../ducks/profile";
import Spinner from "../Spinner";
import UserPreferences from "./preferences/UserPreferences";
import UserProfileInfo from "./UserProfileInfo";

const Profile = () => {
  const { data: profile, isLoading: profileLoading } = useGetProfileQuery();
  const { isLoading: groupsLoading } = useGetGroupsQuery();
  const { isLoading: configLoading } = useGetConfigQuery();

  // The card grows as these load and moves the tabs, so a click on one can miss.
  if (profileLoading || groupsLoading || configLoading) return <Spinner />;

  if (profile?.is_anonymous) {
    return (
      <>
        Please <a href="/">log in</a> to view your profile.
      </>
    );
  }

  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
      <UserProfileInfo />
      <UserPreferences />
    </Box>
  );
};

export default Profile;
