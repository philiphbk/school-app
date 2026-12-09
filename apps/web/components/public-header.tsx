/** Header for signed-out pages: sign-in, invitations and password recovery. */
export function PublicHeader() {
  return (
    <header className="site-header">
      <div className="container">
        <span className="brand">
          <img className="brand-mark" src="/gisl-logo.png" alt="" width={48} height={48} />
          <span>GISL Schools</span>
        </span>
      </div>
    </header>
  );
}
