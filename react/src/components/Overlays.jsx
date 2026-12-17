// 화면 위에 뜨는 창: 결과 창(모달), 게임 도움말
import { useImperativeHandle, useRef } from "react";

const Sound = window.Sound;

// 결과 창. box: { title, text, buttons: [[글, 함수, 종류]], cls } 또는 null(닫힘)
// 버튼을 누르면 창을 닫고 함수를 부른다
export function Modal({ box, onClose }) {
  if (!box) return <div id="modal" className="modal hidden"><div className="modal-box"><h2 id="modal-title"></h2><p id="modal-text"></p><div className="modal-buttons" id="modal-buttons"></div></div></div>;
  return (
    <div id="modal" className={"modal " + (box.cls || "")}>
      <div className="modal-box">
        <h2 id="modal-title">{box.title}</h2>
        <p id="modal-text">{box.text}</p>
        <div className="modal-buttons" id="modal-buttons">
          {box.buttons.map(([label, fn, kind]) => (
            <button key={label} className={"btn " + (kind || "")} onClick={async () => { onClose(); Sound.sfx("click"); if (fn) await fn(); }}>{label}</button>
          ))}
        </div>
      </div>
    </div>
  );
}

// 게임 도움말 창. 부모가 ref.current.open(누른 버튼)으로 연다. 닫으면 연 버튼으로 초점을 돌려준다
export function Help({ ref }) {
  const dialog = useRef(null), opener = useRef(null);

  useImperativeHandle(ref, () => ({
    open(button) { opener.current = button; if (!dialog.current.open) dialog.current.showModal(); },
    get isOpen() { return !!(dialog.current && dialog.current.open); },
  }), []);

  // 닫힌 뒤: 연 버튼이 아직 화면에 있으면 거기로 초점
  function closed() {
    if (opener.current && opener.current.isConnected) opener.current.focus();
  }

  return (
    <dialog id="help-dialog" className="help-dialog" aria-labelledby="help-title" ref={dialog} onClose={closed} onKeyDown={e => e.stopPropagation()}>
      <div className="help-head"><h2 id="help-title">처음 하는 모험가를 위한 도움말</h2><button className="btn ghost small" id="btn-help-close" type="button" autoFocus onClick={() => dialog.current.close()}>닫기</button></div>
      <p className="help-intro">선택지를 고르거나 하고 싶은 말을 입력하세요. 주사위와 체력 계산은 게임이 처리합니다.</p>
      <dl className="help-terms">
        <div><dt>체력 (HP) · 방어도 (AC)</dt><dd>HP는 현재 체력입니다. AC는 공격이 명중하려면 도달해야 할 방어 수치입니다. 공격의 판정 합계가 상대의 AC 이상이면 명중합니다.</dd></div>
        <div><dt>d20 · 2d6은 무슨 뜻인가요?</dt><dd><strong>d20</strong>은 20면 주사위 1개를 굴린다는 뜻입니다. <strong>2d6</strong>은 6면 주사위 2개를 굴려 더한다는 뜻으로, 결과는 2~12입니다. <strong>1d10</strong>은 10면 주사위 1개라서 1~10이 나옵니다.</dd></div>
        <div><dt>+3 · 난이도 (DC)</dt><dd><strong>+3</strong>은 주사위 값에 3을 더하는 보정입니다. 일반 능력 판정은 합계가 DC 이상이면 성공합니다. 예를 들어 주사위 12 + 보정 3 = 15이면 DC 15에 성공합니다.</dd></div>
        <div><dt>이점 · 불리점</dt><dd>이점은 20면 주사위 2개 중 높은 값, 불리점은 낮은 값을 사용합니다. 두 값을 더하는 것은 아닙니다. 결과는 게임이 골라 줍니다.</dd></div>
        <div><dt>행동 · 보너스 행동</dt><dd>전투의 자기 차례에는 보통 행동 1회와 보너스 행동 1회를 사용할 수 있습니다. 각 기술이 어느 쪽을 쓰는지 선택지에 표시됩니다. 둘은 별개이며, 보너스 행동을 두 번 쓸 수 있다는 뜻은 아닙니다.</dd></div>
        <div><dt>숨 고르기 — 체력 회복 (Second Wind)</dt><dd>전사가 자기 차례에 보너스 행동 1회와 남은 사용 횟수 1회를 써서 체력을 회복합니다. 회복량은 <strong>10면 주사위 1개 + 전사 레벨</strong>이며 최대 체력을 넘지 않습니다. 남은 횟수는 상태창에 표시됩니다.</dd></div>
        <div><dt>휴식 · 회복 주사위</dt><dd>안전한 장소의 짧은 휴식은 게임 속 1시간입니다. 남은 회복 주사위를 써서 체력을 회복하고, 숨 고르기는 최대 횟수 안에서 1회 충전됩니다. 긴 휴식은 게임 속 8시간으로 체력과 직업 자원을 회복합니다. 가능한 장소·비용·조건은 휴식 선택지를 확인하세요.</dd></div>
      </dl>
    </dialog>
  );
}
