import React, { useEffect, useState } from "react";
import { Edit3, Sparkles, Trash2 } from "lucide-react";
import { useNavigate, useParams } from "react-router-dom";
import { api } from "../api";
import {
  BackButton,
  Button,
  ClothingForm,
  ClothingImage,
  ErrorAlert,
  Loading,
  Modal,
  OutfitCard,
} from "../components/UI";
import { formatCategorySlot } from "../constants";
import { useToast } from "../components/Toast";

const PRESENTATION_LABELS = {
  flat_lay: "Flat-lay",
  hanger: "On hanger",
  isolated: "Isolated product",
  worn: "Worn by person",
  held: "Held in hands",
};

function toDisplayList(value) {
  if (Array.isArray(value)) {
    return value.map((item) => String(item).trim()).filter(Boolean);
  }
  if (typeof value === "string") {
    return value
      .split(",")
      .map((item) => item.trim())
      .filter(Boolean);
  }
  return [];
}

function formatPresentation(value) {
  if (!value || typeof value !== "string") return "";
  return PRESENTATION_LABELS[value] || value.replace(/_/g, " ");
}

export default function ClothingDetails() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { showToast } = useToast();

  const [item, setItem] = useState(null);
  const [relatedOutfits, setRelatedOutfits] = useState([]);
  const [clothesMap, setClothesMap] = useState({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [editModalOpen, setEditModalOpen] = useState(false);
  const [savingEdit, setSavingEdit] = useState(false);
  const [modalError, setModalError] = useState("");

  useEffect(() => {
    Promise.all([api.getClothing(id), api.listOutfits(), api.listClothes()])
      .then(([itemData, outfitsData, allClothes]) => {
        setItem(itemData);
        const map = {};
        (allClothes || []).forEach((c) => {
          map[c.id] = c;
        });
        setClothesMap(map);

        // Find outfits containing this item
        const matching = (outfitsData || []).filter((o) =>
          o.clothing_item_ids?.includes(id)
        );
        setRelatedOutfits(matching);
      })
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false));
  }, [id]);

  async function handleDelete() {
    if (!window.confirm(`Delete "${item.name}" from your wardrobe?`)) return;
    try {
      await api.deleteClothing(id);
      showToast(
        item?.name
          ? `Deleted "${item.name}" from your wardrobe.`
          : "Clothing piece deleted.",
        "success"
      );
      navigate("/wardrobe");
    } catch (err) {
      const errMsg = err.message || "Failed to delete clothing piece.";
      setError(errMsg);
      showToast(errMsg, "error");
    }
  }

  async function handleUpdate(formData) {
    setSavingEdit(true);
    setModalError("");

    try {
      const updated = await api.updateClothing(id, {
        name: formData.name,
        category: formData.category,
        color: formData.color,
        image: formData.imageFile,
        remove_image: formData.removeImage,
        ai_details: formData.aiDetails,
      });

      setItem(updated);
      setEditModalOpen(false);
      showToast(
        updated?.name
          ? `Updated "${updated.name}" successfully!`
          : "Clothing piece updated successfully!",
        "success"
      );
    } catch (err) {
      const errMsg = err.message || "Failed to update clothing piece.";
      setModalError(errMsg);
      showToast(errMsg, "error");
    } finally {
      setSavingEdit(false);
    }
  }

  if (loading) return <Loading message="Loading piece details…" />;
  if (error) return <ErrorAlert message={error} onRetry={() => navigate("/wardrobe")} />;
  if (!item) return null;

  const aiDetails = item.ai_details || null;
  const secondaryColors = toDisplayList(aiDetails?.secondary_colors);
  const distinctiveDetails = toDisplayList(aiDetails?.distinctive_details);
  const aiMetaRows = [
    {
      label: "Secondary Colors",
      value: secondaryColors.length ? secondaryColors.join(", ") : "",
    },
    { label: "Pattern", value: aiDetails?.pattern || "" },
    { label: "Fit", value: aiDetails?.fit || "" },
    { label: "Sleeve Length", value: aiDetails?.sleeve_length || "" },
    { label: "Neckline", value: aiDetails?.neckline || "" },
    { label: "Material", value: aiDetails?.material || "" },
    {
      label: "Presentation",
      value: formatPresentation(aiDetails?.garment_presentation),
    },
  ].filter((row) => Boolean(row.value && String(row.value).trim()));

  const aiDescription =
    typeof aiDetails?.description === "string" ? aiDetails.description.trim() : "";

  const hasAiSection = Boolean(
    aiDescription || aiMetaRows.length > 0 || distinctiveDetails.length > 0
  );

  return (
    <div>
      <BackButton to="/wardrobe" label="Back to wardrobe" />

      <div className="detail-layout">
        <div className="detail-image">
          <ClothingImage item={item} size="lg" />
        </div>

        <div className="detail-info">
          <div className="eyebrow">CLOTHING PIECE</div>
          <h1>{item.name}</h1>
          <p className="detail-lead">A piece from your personal collection.</p>

          <div className="detail-meta">
            <div>
              <span>Category</span>
              <strong>{formatCategorySlot(item.category)}</strong>
            </div>
            <div>
              <span>Color</span>
              <strong>{item.color}</strong>
            </div>
            <div>
              <span>Added</span>
              <strong>
                {item.created_at
                  ? new Date(item.created_at).toLocaleDateString()
                  : "Recently"}
              </strong>
            </div>
          </div>

          {hasAiSection && (
            <div className="detail-ai-card">
              <div className="detail-ai-header">
                <Sparkles size={14} />
                <span>Garment Details</span>
              </div>

              {aiDescription && (
                <p className="detail-ai-description">{aiDescription}</p>
              )}

              {aiMetaRows.length > 0 && (
                <div className="detail-ai-grid">
                  {aiMetaRows.map((row) => (
                    <div key={row.label} className="detail-ai-field">
                      <span>{row.label}</span>
                      <strong>{row.value}</strong>
                    </div>
                  ))}
                </div>
              )}

              {distinctiveDetails.length > 0 && (
                <div className="detail-ai-tags-group">
                  <span className="detail-ai-tags-label">Distinctive Details</span>
                  <div className="detail-ai-tags">
                    {distinctiveDetails.map((detail) => (
                      <span key={detail} className="detail-ai-tag">
                        {detail}
                      </span>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}

          <div className="detail-actions">
            <Button
              icon={<Edit3 size={16} />}
              variant="secondary"
              onClick={() => setEditModalOpen(true)}
            >
              Edit piece
            </Button>
            <Button
              icon={<Trash2 size={16} />}
              variant="danger"
              onClick={handleDelete}
            >
              Delete
            </Button>
            <Button
              variant="secondary"
              icon={<Sparkles size={16} />}
              onClick={() => navigate("/stylist")}
            >
              Style with AI
            </Button>
          </div>
        </div>
      </div>

      {/* Styled Looks featuring this piece */}
      {relatedOutfits.length > 0 && (
        <section style={{ marginTop: "48px" }}>
          <div className="section-heading">
            <div>
              <div className="eyebrow">COMBINATIONS</div>
              <h2>Styled in {relatedOutfits.length} saved look{relatedOutfits.length > 1 ? "s" : ""}</h2>
            </div>
          </div>
          <div className="outfit-grid">
            {relatedOutfits.map((outfit) => (
              <OutfitCard
                key={outfit.id}
                outfit={outfit}
                clothesMap={clothesMap}
                variant="compact"
              />
            ))}
          </div>
        </section>
      )}

      {/* Unified Edit Modal */}
      <Modal
        isOpen={editModalOpen}
        onClose={() => setEditModalOpen(false)}
        eyebrow="EDIT CLOTHING"
        title="Update Piece"
      >
        <ClothingForm
          initialValues={item}
          onSubmit={handleUpdate}
          onCancel={() => setEditModalOpen(false)}
          submitLabel="Save changes"
          busy={savingEdit}
          error={modalError}
        />
      </Modal>
    </div>
  );
}
