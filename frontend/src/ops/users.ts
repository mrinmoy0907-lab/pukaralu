/** U1-U11 user types of the AMNEX techno-functional spec; "home" is the page each one lands on. */
export interface UserType {
  key: string;
  label: string;
  home: string;
  where: string;
}

export const USER_TYPES: UserType[] = [
  { key: "U1", label: "ICCC Operator", home: "density", where: "ICCC desk" },
  { key: "U2", label: "ICCC Supervisor / Shift In-charge", home: "alerts", where: "ICCC" },
  { key: "U3", label: "Police Sector / Field Officer", home: "field", where: "Field (tablet / phone)" },
  { key: "U4", label: "Mela Officer / District Collector", home: "command", where: "Command centre" },
  { key: "U5", label: "Planner / GIS Analyst", home: "areas", where: "Planning office" },
  { key: "U6", label: "Health / Fire / SDRF Team", home: "field", where: "Field" },
  { key: "U7", label: "Traffic & Transport Officer", home: "traffic", where: "Traffic control" },
  { key: "U8", label: "Lost & Found Help Desk", home: "lostfound", where: "Help desk" },
  { key: "U9", label: "Pilgrim (mobile app)", home: "app", where: "Phone" },
  { key: "U10", label: "System Administrator / Integrator", home: "integration", where: "ICCC IT" },
  { key: "U11", label: "Camera SI / VA Partner", home: "cameras", where: "SI team" },
];

