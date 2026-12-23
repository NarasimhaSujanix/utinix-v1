// What the profile form may change. Department is identity: it comes from the organisation's
// directory through the signed-in session and is never set by the user (invariant I-2).

export interface ProfileForm {
  nickname: string;
  dept: string;
  lang: string;
  context: string;
}

export type ProfileEdit = Omit<ProfileForm, "dept">;

export const profilePatch = ({ nickname, lang, context }: ProfileForm): ProfileEdit => ({ nickname, lang, context });
