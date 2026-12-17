// One page failing must not blank the console: the rail, the health bar and the dock stay up,
// and the page says what broke.
import { TriangleAlert } from "lucide-react";
import { Component, type ReactNode } from "react";
import { Button } from "@/ui";

interface Props {
  /** Changes when the route changes, which clears the error. */
  resetKey: string;
  children: ReactNode;
}

interface State {
  error: Error | null;
  key: string;
}

export class PageBoundary extends Component<Props, State> {
  override state: State = { error: null, key: this.props.resetKey };

  static getDerivedStateFromError(error: Error): Partial<State> {
    return { error };
  }

  static getDerivedStateFromProps(props: Props, state: State): Partial<State> | null {
    return props.resetKey === state.key ? null : { error: null, key: props.resetKey };
  }

  override render(): ReactNode {
    const { error } = this.state;
    if (!error) return this.props.children;
    return (
      <div role="alert" className="mx-auto max-w-xl rounded-lg border border-down/40 p-5">
        <div className="flex items-center gap-2 text-sm font-medium text-down">
          <TriangleAlert className="size-4" strokeWidth={1.75} aria-hidden />
          This page stopped working
        </div>
        <p className="pt-2 text-sm text-ink-2">
          The rest of the console is unaffected. The error was:
        </p>
        <pre className="mt-2 overflow-x-auto rounded-md bg-hover p-3 text-xs whitespace-pre-wrap text-ink-2">
          {error.message}
        </pre>
        <div className="pt-4">
          <Button
            onClick={() => {
              this.setState({ error: null });
            }}
          >
            Try again
          </Button>
        </div>
      </div>
    );
  }
}
