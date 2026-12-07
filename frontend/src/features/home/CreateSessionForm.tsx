import { useRef, useState, type FormEvent } from "react";
import { useNavigate } from "react-router";
import { ApiProblemError, getApiErrorMessage } from "../../api/errors";
import { Field } from "../../components/Field";
import { useCreateSession } from "../projects/hooks";

interface CreateOperation {
  fingerprint: string;
  key: string;
}

export function CreateSessionForm() {
  const [name, setName] = useState("");
  const operation = useRef<CreateOperation | null>(null);
  const createSession = useCreateSession();
  const navigate = useNavigate();

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const command = { name };
    const fingerprint = JSON.stringify(command);
    if (operation.current?.fingerprint !== fingerprint) {
      operation.current = { fingerprint, key: window.crypto.randomUUID() };
    }
    const idempotencyKey = operation.current.key;
    createSession.mutate(
      { command, idempotencyKey },
      {
        onSuccess: (project) => {
          operation.current = null;
          void navigate(`/p/${encodeURIComponent(project.id)}`);
        },
      },
    );
  }

  const nameTaken =
    createSession.error instanceof ApiProblemError && createSession.error.code === "PROJECT_NAME_TAKEN";
  const error = createSession.error ? getApiErrorMessage(createSession.error) : undefined;

  return (
    <section aria-labelledby="create-session-title" className="home-section">
      <h2 id="create-session-title">Create a session</h2>
      <form className="create-session-form" onSubmit={submit}>
        <Field
          error={nameTaken ? error : undefined}
          htmlFor="session-name"
          label="Session name"
        >
          <input
            aria-describedby={nameTaken ? "session-name-error" : undefined}
            aria-invalid={nameTaken}
            autoComplete="off"
            className="field__input"
            disabled={createSession.isPending}
            id="session-name"
            name="name"
            onChange={(event) => {
              setName(event.currentTarget.value);
              createSession.reset();
            }}
            required
            value={name}
          />
        </Field>
        {error && !nameTaken ? <p className="field__error" role="alert">{error}</p> : null}
        <button className="button" disabled={createSession.isPending} type="submit">
          {createSession.isPending ? "Creating session..." : "Create session"}
        </button>
      </form>
    </section>
  );
}
