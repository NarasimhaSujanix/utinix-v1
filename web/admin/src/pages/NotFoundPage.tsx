import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Typography from "@mui/material/Typography";
import { useLocation, Navigate } from "react-router";
import { Link as RouterLink } from "react-router";
import { navSections } from "../config/navigation";

export function NotFoundPage() {
  const { pathname } = useLocation();
  // A bare section path (/access) opens that section's first page.
  const section = navSections.find((s) => `/${s.key}` === pathname);
  const first = section?.pages[0]?.key;
  if (section && first) return <Navigate to={`/${section.key}/${first}`} replace />;
  return (
    <Box sx={{ textAlign: "center", py: 10 }}>
      <Typography variant="h1" component="h1">Page not found</Typography>
      <Typography color="text.secondary" sx={{ my: 2 }}>There is no page at this address in the admin console.</Typography>
      <Button component={RouterLink} to="/" variant="contained">Back to overview</Button>
    </Box>
  );
}
